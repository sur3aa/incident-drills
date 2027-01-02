import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import psycopg
import pytest

from shop.api import look_at_database
from shop.worker import pay_one, wait_before


def order(**changes):
    return {"id": str(uuid.uuid4()), "item": "lamp", "cents": 2500, **changes}


def provider(answer):
    """A payment company that answers with this function, and remembers what it was asked."""
    asked = []

    def handle(request):
        asked.append(request)
        return answer(request)
    return httpx.Client(transport=httpx.MockTransport(handle), base_url="http://payments"), asked


def test_sending_an_order_twice_buys_it_once(client, db):
    o = order()
    with ThreadPoolExecutor(8) as many:
        answers = list(many.map(lambda _: client.post("/orders", json=o).status_code, range(8)))
    assert answers == [202] * 8
    assert db.execute("SELECT count(*) FROM orders").fetchone()[0] == 1


def test_an_id_cannot_be_reused_for_something_else(client, db):
    o = order()
    client.post("/orders", json=o)
    assert client.post("/orders", json={**o, "cents": 1}).status_code == 409


@pytest.mark.parametrize("bad", [{"cents": 0}, {"cents": -5}, {"item": ""}, {"id": "1"}])
def test_bad_orders_are_refused(client, db, bad):
    assert client.post("/orders", json=order(**bad)).status_code == 422


def test_paid_orders_are_not_paid_again(client, db):
    o = order()
    client.post("/orders", json=o)
    company, asked = provider(lambda r: httpx.Response(200))
    assert pay_one(db, company) is True
    assert pay_one(db, company) is False
    assert len(asked) == 1
    assert client.get(f"/orders/{o['id']}").json()["status"] == "paid"


@pytest.mark.parametrize("answer", [lambda r: httpx.Response(503), lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow"))])
def test_a_failed_payment_waits_and_tries_again(client, db, answer):
    o = order()
    client.post("/orders", json=o)
    company, _ = provider(answer)
    pay_one(db, company)
    assert pay_one(db, company) is False, "it should be waiting, not trying again at once"
    db.execute("UPDATE orders SET next_try_at = now()")
    company, asked = provider(lambda r: httpx.Response(200))
    pay_one(db, company)
    assert client.get(f"/orders/{o['id']}").json() == {"id": o["id"], "status": "paid", "attempts": 2}
    assert o["id"] in asked[0].content.decode(), "the company needs the same id to spot a repeat"


def test_two_workers_never_take_the_same_order(client, db):
    client.post("/orders", json=order())
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as second:
        other, other_asked = provider(lambda r: httpx.Response(200))

        def answer(request):
            assert pay_one(second, other) is False  # while the first is still paying
            return httpx.Response(200)
        company, _ = provider(answer)
        assert pay_one(db, company) is True
    assert other_asked == []


def test_the_wait_grows_and_then_stops_growing():
    assert [wait_before(n) for n in (1, 2, 3, 6, 50)] == [2, 4, 8, 60, 60]


def test_a_locked_table_gives_a_quick_no(client, db):
    with psycopg.connect(os.environ["DATABASE_URL"]) as careless:
        careless.execute("LOCK TABLE orders")
        answer = client.post("/orders", json=order())
        assert answer.status_code == 503 and answer.elapsed.total_seconds() < 3
    assert client.post("/orders", json=order()).status_code == 202


def number(client, name):
    lines = client.get("/metrics").text.splitlines()
    return float(next(line for line in lines if line.startswith(name + " ")).split()[1])


def test_an_order_that_keeps_failing_still_shows_up(client, db):
    db.execute("INSERT INTO orders (id, item, cents, attempts, created_at, next_try_at) VALUES"
               " (%s, 'lamp', 2500, 9, now() - interval '1 hour', now() + interval '50 seconds')", (str(uuid.uuid4()),))
    look_at_database()
    assert number(client, "shop_oldest_due_order_seconds") == 0
    assert number(client, "shop_oldest_unpaid_order_seconds") >= 3600


def test_overdue_and_paid_orders_are_told_apart(client, db):
    db.execute("INSERT INTO orders (id, item, cents, status, created_at, next_try_at) VALUES"
               " (%s, 'lamp', 2500, 'waiting', now() - interval '30 seconds', now() - interval '30 seconds'),"
               " (%s, 'lamp', 2500, 'paid', now() - interval '1 day', now() - interval '1 day')",
               (str(uuid.uuid4()), str(uuid.uuid4())))
    look_at_database()
    assert 30 <= number(client, "shop_oldest_due_order_seconds") < 60
    assert 30 <= number(client, "shop_oldest_unpaid_order_seconds") < 60


def wait_for_database_up(client, value):
    for _ in range(50):
        if number(client, "shop_database_up") == value:
            return True
        time.sleep(0.1)
    return False


def test_the_database_check_survives_a_surprise(client, db):
    assert wait_for_database_up(client, 1)
    db.execute("ALTER TABLE orders RENAME TO gone")
    try:
        assert wait_for_database_up(client, 0), "no orders table means no orders"
    finally:
        db.execute("ALTER TABLE gone RENAME TO orders")
    assert wait_for_database_up(client, 1), "the check stopped looking"


def test_order_ids_never_become_labels(client, db):
    o = order()
    client.post("/orders", json=o)
    client.get(f"/orders/{o['id']}")
    text = client.get("/metrics").text
    assert o["id"] not in text and 'route="/orders/{order_id}"' in text


def test_every_alert_has_a_runbook_and_a_drill():
    from pathlib import Path

    import drill
    root = Path(drill.__file__).parent
    rules = (root / "monitoring/alerts.yml").read_text()
    alerts = {line.split("alert:")[1].strip() for line in rules.splitlines() if "- alert:" in line}
    drilled = {expected for _, expected, _ in drill.DRILLS.values()} | {a for _, _, fair in drill.DRILLS.values() for a in fair}
    assert alerts == {p.stem for p in (root / "runbooks").glob("*.md")} == drilled - {None}
