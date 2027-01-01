"""Takes the payment for each waiting order, and tries again later when it fails."""
import os
import time

import httpx
import psycopg
from prometheus_client import Counter, start_http_server

from shop.log import log

payments = Counter("shop_payments_total", "Payment attempts", ["result"])
for result in ("ok", "failed"):
    payments.labels(result)  # so both exist, at zero, before the first payment


def wait_before(attempt):
    """2, 4, 8... seconds, up to a minute, so a provider that is struggling isn't hammered."""
    return min(60, 2 ** attempt)


def pay_one(db, client):
    """Returns False when nothing is due."""
    with db.transaction():
        # SKIP LOCKED lets two workers run side by side without taking the same order.
        row = db.execute("SELECT id, cents, attempts FROM orders WHERE status = 'waiting' AND next_try_at <= now()"
                         " ORDER BY next_try_at LIMIT 1 FOR UPDATE SKIP LOCKED").fetchone()
        if not row:
            return False
        order, cents, attempts = row[0], row[1], row[2] + 1
        try:
            # The order id goes along, so a payment that worked but whose answer got lost isn't taken twice.
            client.post("/pay", json={"order": str(order), "cents": cents}).raise_for_status()
        except httpx.HTTPError as e:
            payments.labels("failed").inc()
            delay = wait_before(attempts)
            log("payment_failed", order=order, attempt=attempts, error=type(e).__name__, retry_in=delay)
            db.execute("UPDATE orders SET attempts = %s, next_try_at = now() + make_interval(secs => %s) WHERE id = %s",
                       (attempts, delay, order))
        else:
            payments.labels("ok").inc()
            db.execute("UPDATE orders SET status = 'paid', attempts = %s, paid_at = now() WHERE id = %s", (attempts, order))
    return True


def main():
    start_http_server(9000)
    client = httpx.Client(base_url=os.environ["PAYMENTS_URL"], timeout=3)
    while True:
        try:
            with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, connect_timeout=2) as db:
                log("worker_ready")
                while True:
                    if not pay_one(db, client):
                        time.sleep(0.2)
        except psycopg.Error as e:
            log("worker_lost_database", error=type(e).__name__)
            time.sleep(1)


if __name__ == "__main__":
    main()
