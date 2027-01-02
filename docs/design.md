# Design notes

## Alerts

**An alert should name the cause, not just the pain.** "Orders are failing" sends you to four places. A locked table and a stopped database look the same to a customer, but the fix for one makes no sense for the other, so they have separate alerts.

**One alert is only about the pain.** `OrdersNotMoving` fires when a payment is overdue, whatever the reason. It's there for the failure I didn't think of.

**Slow isn't an emergency.** In one drill every payment takes 0.3 seconds longer and still works. If that woke somebody, they'd learn to ignore the next one. So the drill fails if *anything* fires.

**One failed payment isn't one either.** `PaymentsFailing` needs more than half to fail, over more than ten attempts.

## The quiet night

`PaymentsFailing` needs more than ten attempts in 20 seconds. At night there aren't that many. `OrdersNotMoving` was meant to catch what the others miss, but it asked whether a payment was *overdue*. An order that has just failed has its next try planned, so it never is.

So payments could fail all night and every alert stayed quiet. I only saw it when I wrote a drill with one customer every 20 seconds.

Now the safety net also looks at how old the oldest unpaid order is. Over a minute means it has been tried several times and isn't going through. That's the slowest alert here, at 78 seconds, because at night the first failure can take 20 seconds to arrive.

One order that always fails sets it off too. That's on purpose: somebody is waiting for that one.

## Seeing the database when the database is the problem

The API has five database connections. When a table is locked, all five are soon stuck waiting, and a check that asks for a sixth gets stuck as well. The monitoring would go blind at the worst time.

So the check has a connection of its own, made fresh each time. It also asks two separate questions: how many queries are blocked, which still works with the table locked, and then how old the oldest due order is, which doesn't.

Every query has a limit too: 1.5 seconds for a lock, 2 seconds in total. A customer gets a quick "try again in a moment" instead of a page that never loads.

## Not losing an order, and not charging twice

- The customer's browser chooses the order id. Sending the same order again returns the same order.
- The id goes to the payment company as well. If the payment works but the answer is lost, the next attempt uses the same id, and they can see it's a repeat. This needs a payment company that supports it. Most do, often as an "idempotency key".
- The worker holds a lock on one order while it pays. If the worker dies, the database lets go and another worker picks it up.

Holding that lock during a call to another company is a trade. It's simple and safe, but each worker pays one order at a time and keeps a transaction open for up to 3 seconds. A busy shop would mark the order as taken, let go, and deal with workers that die halfway.

## How I know the drills work

If every drill passes, either the alerts are good or the drills can't fail. So after the real run, GitHub spoils one alert on purpose and checks that its drill reports it.

A drill takes a minute or more, too slow to try every mistake. [Rule tests](../monitoring/alerts.test.yml) play made-up numbers through the alerts in about a second, and check when each one fires and when it has to stay quiet.

## What this leaves out

- **Nobody is actually paged.** Prometheus decides that an alert is firing. Sending it to a phone is Alertmanager's job.
- **Prometheus can go down too**, and then it's silent. Something outside needs to watch it.
- **One of everything.** A real shop would run two copies of the API and a spare database.
- **No passwords or sign-in.** The ports are open to this computer only. Don't put it on the internet.
