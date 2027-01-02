"""Breaks the running shop on purpose, and measures how long the alerts take to notice and to clear.

    docker compose up -d --build --wait
    python drill.py                  every drill
    python drill.py database-locked  just one

Exits with 1 when an alert that should fire doesn't, when a wrong one does, or when an order is lost.
"""
import json
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager

import httpx

SHOP, PAYMENTS, PROMETHEUS = "http://127.0.0.1:8000", "http://127.0.0.1:8001", "http://127.0.0.1:9090"
PATIENCE = 120


def compose(*words, **options):
    return subprocess.run(["docker", "compose", *words], check=True, capture_output=True, text=True, **options).stdout


def sql(query):
    return compose("exec", "-T", "db", "psql", "-U", "postgres", "-Atc", query).strip()


def firing():
    found = httpx.get(f"{PROMETHEUS}/api/v1/alerts", timeout=5).json()["data"]["alerts"]
    return {a["labels"]["alertname"] for a in found if a["state"] == "firing"}


# ---------- ways to break it ----------

@contextmanager
def stopped(service):
    compose("stop", "-t", "1", service)
    try:
        yield
    finally:
        compose("start", service)


@contextmanager
def frozen(service):
    """Still running as far as Docker knows, but doing nothing. Harder to spot than a crash."""
    compose("pause", service)
    try:
        yield
    finally:
        compose("unpause", service)


@contextmanager
def payments(mode):
    httpx.put(f"{PAYMENTS}/mode/{mode}").raise_for_status()
    try:
        yield
    finally:
        httpx.put(f"{PAYMENTS}/mode/ok").raise_for_status()


@contextmanager
def quiet_night():
    """Payments fail while hardly anybody is ordering, so there are only a few failures to see."""
    customers.pause = 20
    try:
        # Orders left from the last drill would make it busy, so let them through, and out of the last 20 seconds.
        wait_until(lambda: sql("SELECT count(*) FROM orders WHERE status = 'waiting'") == "0", PATIENCE)
        time.sleep(25)
        with payments("down"):
            yield
    finally:
        customers.pause = 0.5


@contextmanager
def locked_table():
    """Somebody runs a change by hand and goes to lunch without finishing it."""
    lunch = subprocess.Popen(
        ["docker", "compose", "exec", "-T", "-e", "PGAPPNAME=lunch", "db", "psql", "-U", "postgres", "-c",
         "BEGIN; LOCK TABLE orders; SELECT pg_sleep(600);"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        yield
    finally:
        sql("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = 'lunch'")
        lunch.wait(10)


# name: how to break it, the alert that names the cause, others that are fair at the same time
DRILLS = {
    "api-stopped": (lambda: stopped("api"), "ApiDown", set()),
    "database-stopped": (lambda: stopped("db"), "DatabaseDown", set()),
    "database-locked": (locked_table, "DatabaseBlocked", set()),
    "worker-frozen": (lambda: frozen("worker"), "WorkerDown", {"OrdersNotMoving"}),
    "payments-down": (lambda: payments("down"), "PaymentsFailing", {"OrdersNotMoving"}),
    "payments-down-at-night": (quiet_night, "OrdersNotMoving", set()),
    # Slower, but everything still gets paid. Waking somebody for this is how people learn to ignore alerts.
    "payments-slow": (lambda: payments("slow"), None, set()),
}


class Customers(threading.Thread):
    """Two orders a second, unless it is a quiet night. Remembers every order the shop said yes to."""

    def __init__(self):
        super().__init__(daemon=True)
        self.accepted, self.refused, self.pause, self.done = [], 0, 0.5, threading.Event()

    def run(self):
        with httpx.Client(base_url=SHOP, timeout=5) as shop:
            while not self.done.wait(self.pause):
                order = str(uuid.uuid4())
                try:
                    shop.post("/orders", json={"id": order, "item": "lamp", "cents": 2500}).raise_for_status()
                    self.accepted.append(order)
                except httpx.HTTPError:
                    self.refused += 1


customers = Customers()


def wait_until(test, seconds):
    began = time.monotonic()
    while time.monotonic() - began < seconds:
        if test():
            return round(time.monotonic() - began)
        time.sleep(0.5)
    return None


def run(name):
    break_it, expected, fair = DRILLS[name]
    seen, problems = set(), []

    def look():
        seen.update(firing())
        return expected in seen

    if wait_until(lambda: not firing(), PATIENCE) is None:
        return {"drill": name, "problems": [f"already firing before the drill: {sorted(firing())}"]}
    with break_it():
        noticed = wait_until(look, PATIENCE if expected else 45)
        if expected:
            wait_until(lambda: look() and False, 15)  # stay broken a little longer, to catch wrong alerts too
    cleared = wait_until(lambda: not firing(), PATIENCE)

    if expected and noticed is None:
        problems.append(f"{expected} never fired")
    if cleared is None:
        problems.append(f"still firing after the fix: {sorted(firing())}")
    if wrong := seen - fair - {expected}:
        problems.append(f"fired for the wrong reason: {sorted(wrong)}")
    return {"drill": name, "alert": expected, "noticed": noticed, "cleared": cleared,
            "also": sorted(seen - {expected}), "problems": problems}


def main(names):
    unknown = set(names) - set(DRILLS)
    if unknown:
        sys.exit(f"No drill called {', '.join(unknown)}. Choose from: {', '.join(DRILLS)}")
    ready = wait_until(lambda: 'shop_payments_total{result="ok"}' in compose(
        "exec", "-T", "worker", "python", "-c",
        "import urllib.request as u; print(u.urlopen('http://localhost:9000').read().decode())"), 30)
    if ready is None:
        sys.exit("The worker isn't ready")
    customers.start()
    time.sleep(10)
    results = []
    for name in names or DRILLS:
        results.append(run(name))
        print(json.dumps(results[-1]), flush=True)
    customers.done.set()
    customers.join()

    # The question that matters most: did everyone we said yes to get charged?
    unpaid = wait_until(lambda: sql("SELECT count(*) FROM orders WHERE status = 'waiting'") == "0", PATIENCE) is None
    paid = set(sql("SELECT id FROM orders WHERE status = 'paid'").splitlines())
    lost = set(customers.accepted) - paid

    table = ["| Drill | Alert | Noticed after | Cleared after | Also fired |", "| --- | --- | --- | --- | --- |"]
    for r in results:
        table.append(f"| {r['drill']} | {r.get('alert') or 'none, and none should'} | "
                     + " | ".join(f"{r[k]} s" if r.get(k) is not None else "-" for k in ("noticed", "cleared"))
                     + f" | {', '.join(r.get('also', [])) or '-'} |")
    table += ["", f"{len(customers.accepted)} orders accepted, {len(lost)} lost, {customers.refused} refused while it was broken."]
    with open("results.md", "w", encoding="utf-8") as f:
        f.write("\n".join(table) + "\n")
    print("\n" + "\n".join(table))

    problems = [f"{r['drill']}: {p}" for r in results for p in r["problems"]]
    if lost or unpaid:
        problems.append(f"{len(lost)} accepted orders were never paid")
    print("\n".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
