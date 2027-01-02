"""Takes orders. It saves them and answers; the worker takes the payment later."""
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, Field

from shop.log import log

DATABASE_URL = os.environ["DATABASE_URL"]
# A customer shouldn't wait long to hear "no". Without these limits, one stuck query holds every connection.
LIMITS = "-c statement_timeout=2000 -c lock_timeout=1500"

requests = Counter("shop_requests_total", "Requests answered", ["route", "status"])
seconds = Histogram("shop_request_seconds", "Time to answer", ["route"], buckets=(.01, .05, .1, .25, .5, 1, 2, 5))
database_up = Gauge("shop_database_up", "1 when the database answers")
blocked = Gauge("shop_database_blocked_queries", "Queries waiting for somebody else's lock")
oldest = Gauge("shop_oldest_due_order_seconds", "How long the most overdue payment has been waiting")
unpaid = Gauge("shop_oldest_unpaid_order_seconds", "How long ago the oldest unpaid order came in, tries included")

pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=5, timeout=2, open=False,
                      kwargs={"options": LIMITS, "connect_timeout": 2}, check=ConnectionPool.check_connection)


def look_at_database():
    """Runs on its own connection, so a full pool can't hide the reason the pool is full."""
    with psycopg.connect(DATABASE_URL, options=LIMITS, connect_timeout=2, autocommit=True) as db:
        database_up.set(1)
        # These two are separate on purpose: the first still works when the orders table is locked.
        blocked.set(db.execute("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'").fetchone()[0])
        # An order that keeps failing always has its next try ahead of it, so it is never overdue. Its age shows it.
        due, age = db.execute(
            "SELECT coalesce(extract(epoch FROM now() - min(next_try_at) FILTER (WHERE next_try_at <= now())), 0),"
            " coalesce(extract(epoch FROM now() - min(created_at)), 0) FROM orders WHERE status = 'waiting'").fetchone()
        oldest.set(due)
        unpaid.set(age)


def watch(stop):
    while not stop.wait(1):
        try:
            look_at_database()
        except psycopg.errors.LockNotAvailable:
            pass  # the blocked count above has already said so
        except psycopg.Error as e:
            # Any error, not only a lost connection. If this thread died, the last good numbers would stay up for ever.
            database_up.set(0)
            log("database_check_failed", error=type(e).__name__)


@asynccontextmanager
async def life(app):
    for attempt in range(30):
        try:
            with psycopg.connect(DATABASE_URL, connect_timeout=2) as db:
                # Two copies starting together would both try to create the table.
                db.execute("SELECT pg_advisory_xact_lock(1)")
                db.execute(Path(__file__).with_name("schema.sql").read_text())
            break
        except psycopg.OperationalError:
            if attempt == 29:
                raise
            time.sleep(1)
    pool.open()
    stop = threading.Event()
    threading.Thread(target=watch, args=(stop,), daemon=True).start()
    yield
    stop.set()
    pool.close()


app = FastAPI(title="Shop", lifespan=life)


@app.middleware("http")
async def measure(request: Request, call_next):
    if request.url.path == "/metrics":
        return await call_next(request)
    began, status, request_id = time.perf_counter(), 500, uuid.uuid4().hex[:12]
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-Id"] = request_id
        return response
    finally:
        # The route, not the address: one label per order id would fill the monitoring system.
        route = getattr(request.scope.get("route"), "path", "unknown")
        took = time.perf_counter() - began
        requests.labels(route, status).inc()
        seconds.labels(route).observe(took)
        if status >= 500:
            log("request_failed", request_id=request_id, route=route, status=status, ms=round(took * 1000))


@app.exception_handler(PoolTimeout)
@app.exception_handler(psycopg.OperationalError)
def database_trouble(request, error):
    log("database_error", error=type(error).__name__)
    return Response('{"detail":"Try again in a moment"}', 503, media_type="application/json", headers={"Retry-After": "5"})


class NewOrder(BaseModel):
    id: uuid.UUID
    item: str = Field(min_length=1, max_length=100)
    cents: int = Field(gt=0, le=10_000_000)


@app.post("/orders", status_code=202)
def create(order: NewOrder):
    """The customer's browser makes the id, so sending the same order twice doesn't buy it twice."""
    with pool.connection() as db:
        db.execute("INSERT INTO orders (id, item, cents) VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING",
                   (order.id, order.item, order.cents))
        item, cents, status = db.execute("SELECT item, cents, status FROM orders WHERE id = %s", (order.id,)).fetchone()
    if (item, cents) != (order.item, order.cents):
        raise HTTPException(409, "That id belongs to a different order")
    return {"id": order.id, "status": status}


@app.get("/orders/{order_id}")
def read(order_id: uuid.UUID):
    with pool.connection() as db:
        row = db.execute("SELECT status, attempts FROM orders WHERE id = %s", (order_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No such order")
    return {"id": order_id, "status": row[0], "attempts": row[1]}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
