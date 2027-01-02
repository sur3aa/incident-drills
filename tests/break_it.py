"""Put one fault at a time into the shop and its alerts, and check that the tests notice.

    python tests/break_it.py

Needs Postgres, as the tests do, and Docker for the alert rules.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API, WORKER, ALERTS = "shop/api.py", "shop/worker.py", "monitoring/alerts.yml"

SHOP = [
    ("sending an order twice is an error", API, " ON CONFLICT (id) DO NOTHING", ""),
    ("an id can be used again for another order", API, "if (item, cents) != (order.item, order.cents):", "if False:"),
    ("a free order is accepted", API, "gt=0, le=10_000_000", "ge=0, le=10_000_000"),
    ("a locked table keeps customers waiting", API, '"-c statement_timeout=2000 -c lock_timeout=1500"', '""'),
    ("every order id becomes a label", API, 'getattr(request.scope.get("route"), "path", "unknown")', "request.url.path"),
    ("an order that keeps failing looks fine", API, "unpaid.set(age)", "unpaid.set(due)"),
    ("orders that aren't due count as overdue", API, " FILTER (WHERE next_try_at <= now())", ""),
    ("paid orders count as waiting", API, "FROM orders WHERE status = 'waiting'\").fetchone()", "FROM orders\").fetchone()"),
    ("the database check dies of a surprise", API, "except psycopg.Error as e:", "except psycopg.OperationalError as e:"),
    ("two workers take the same order", WORKER, " FOR UPDATE SKIP LOCKED", ""),
    ("the second worker waits for the first", WORKER, "FOR UPDATE SKIP LOCKED", "FOR UPDATE"),
    ("a failed payment is tried again at once", WORKER, " AND next_try_at <= now()", ""),
    ("the wait never stops growing", WORKER, "min(60, 2 ** attempt)", "2 ** attempt"),
    ("a slow payment company stops the worker", WORKER, "except httpx.HTTPError as e:", "except httpx.HTTPStatusError as e:"),
    ("the payment company can't spot a repeat", WORKER, '"order": str(order)', '"order": str(time.time())'),
    ("a refused payment counts as paid", WORKER, ".raise_for_status()", ""),
    ("an alert has no drill", "drill.py", '"DatabaseBlocked"', '"DatabaseDown"'),
]
RULES = [
    ("a stopped shop goes unseen", ALERTS, 'up{job="api"} == 0', 'up{job="api"} == 2'),
    ("the worker's alert watches the shop", ALERTS, 'up{job="worker"} == 0', 'up{job="api"} == 0'),
    ("a lost database goes unseen", ALERTS, "shop_database_up == 0", "shop_database_up == 2"),
    ("the database alert takes a minute", ALERTS, "shop_database_up == 0\n        for: 6s", "shop_database_up == 0\n        for: 60s"),
    ("one stuck query isn't enough", ALERTS, "blocked_queries > 0", "blocked_queries > 1"),
    ("a short lock wakes somebody", ALERTS, "blocked_queries > 0\n        for: 10s", "blocked_queries > 0\n        for: 0s"),
    ("a third of payments failing wakes somebody", ALERTS, "> 0.5", "> 0.2"),
    ("one failed payment wakes somebody", ALERTS, "[20s])) > 10", "[20s])) > 0"),
    ("nobody hears that payments fail", ALERTS, "> 0.5", "> 1"),
    ("orders nobody takes go unseen", ALERTS, "shop_oldest_due_order_seconds > 20", "shop_oldest_due_order_seconds > 2000"),
    ("a quiet night goes unseen", ALERTS, " or shop_oldest_unpaid_order_seconds > 60", ""),
]


def shop():
    # Some of these faults make a test wait for ever, so a test that never ends counts as noticing.
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
                           cwd=ROOT, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return True
    return answer(r, "failed")


def rules():
    return answer(subprocess.run(["docker", "run", "--rm", "--entrypoint", "promtool", "-v", f"{ROOT / 'monitoring'}:/m",
                                  "prom/prometheus:v3.5.0", "test", "rules", "/m/alerts.test.yml"],
                                 capture_output=True, text=True), "FAILED")


def answer(r, sign):
    if r.returncode and sign not in r.stdout + r.stderr:
        sys.exit(r.stdout + r.stderr)  # it broke in some other way, which proves nothing
    return r.returncode != 0


def main():
    missed = 0
    for faults, noticed in ((SHOP, shop), (RULES, rules)):
        if noticed():
            sys.exit(f"The {noticed.__name__} tests fail before anything is broken")
        for name, file, old, new in faults:
            path = ROOT / file
            good = path.read_bytes()
            text = good.decode("utf-8").replace("\r\n", "\n")
            if text.count(old) != 1:
                sys.exit(f"{name}: the text to change is in {file} {text.count(old)} times, not once")
            try:
                path.write_bytes(text.replace(old, new).encode("utf-8"))
                seen = noticed()
            finally:
                path.write_bytes(good)
            missed += not seen
            print("noticed " if seen else "MISSED  ", name, flush=True)
    total = len(SHOP) + len(RULES)
    print(f"\n{total - missed} of {total} faults noticed")
    sys.exit(missed > 0)


if __name__ == "__main__":
    main()
