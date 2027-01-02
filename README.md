# Incident drills

[![tests](https://github.com/sur3aa/incident-drills/actions/workflows/tests.yml/badge.svg)](https://github.com/sur3aa/incident-drills/actions/workflows/tests.yml)

A monitoring lab: a small online shop on Docker with Postgres, a background worker, Prometheus and six alerts. A script causes seven real faults, one at a time. It times how long the right alert takes, checks that the wrong ones stay quiet, and counts the orders to prove none were lost.

![Seven things I broke, the alert that fired for each, and how fast. 354 orders accepted, none lost](img/results.png)

The numbers come from [this run on GitHub](https://github.com/sur3aa/incident-drills/actions/runs/53232420261):

| What I break | Alert that should fire | Noticed after | Cleared after the fix |
| --- | --- | --- | --- |
| Stop the shop | `ApiDown` | 12 s | 2 s |
| Stop the database | `DatabaseDown` | 6 s | 3 s |
| Lock a table and walk away | `DatabaseBlocked` | 12 s | 3 s |
| Freeze the worker without stopping it | `WorkerDown` | 14 s | 3 s |
| Payment company returns errors | `PaymentsFailing` | 14 s | 11 s |
| The same, on a quiet night with few orders | `OrdersNotMoving` | 78 s | 61 s |
| Payment company is slow, but works | none | stayed quiet | |

Customers kept ordering the whole time. The shop accepted 354 orders and every one was paid for. It refused 78 while it was broken.

The quiet night is there because my alerts missed it. Payments failed for two minutes and [nothing fired](https://github.com/sur3aa/incident-drills/actions/runs/53232390866). [Why, and what I changed](docs/design.md#the-quiet-night).

The times are this short because the lab checks every 2 seconds. Real systems check every 15 to 30, so expect minutes there.

## The shop

```mermaid
flowchart LR
    C[Customers] --> A[API]
    A --> D[(Postgres)]
    W[Worker] --> D
    W --> P[Payment company]
    M[Prometheus] -. checks every 2 s .-> A
    M -. checks every 2 s .-> W
```

The API saves an order and answers straight away. The worker takes the payment afterwards, so a payment company that's down never stops anyone from ordering.

## Try it

You need Docker and Python 3.12.

```console
$ docker compose up -d --build --wait
$ pip install httpx
$ python drill.py database-locked
```

Open http://localhost:9090/alerts while it runs to watch the alert turn red. `python drill.py` alone runs all seven in about seven minutes. `docker compose down -v` removes everything.

To practise, ask a friend to pick the drill. Work from the alert and its runbook, and see if you find the cause before they tell you.

## Runbooks

One for each alert: [ApiDown](runbooks/ApiDown.md) · [DatabaseDown](runbooks/DatabaseDown.md) · [DatabaseBlocked](runbooks/DatabaseBlocked.md) · [WorkerDown](runbooks/WorkerDown.md) · [PaymentsFailing](runbooks/PaymentsFailing.md) · [OrdersNotMoving](runbooks/OrdersNotMoving.md)

A test fails if an alert has no runbook or no drill. [Another](tests/break_it.py) puts 28 faults into the shop and its alerts, one at a time, and fails if any goes unnoticed.

## How it's put together

[Design notes](docs/design.md) cover why the alerts are written the way they are, what this leaves out, and how I know the drills themselves work.

MIT licence.
