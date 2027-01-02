# OrdersNotMoving

**What it means:** an order has waited too long for its payment. Either nobody tried for 20 seconds, or it has been failing for a minute. This is the safety net. It doesn't say why.

1. Is another alert firing? Follow that one. This is a symptom of it.
2. No other alert? See if the payments are being tried and failing. On a quiet night there are too few for `PaymentsFailing`:

   ```sql
   SELECT id, attempts, created_at, next_try_at FROM orders WHERE status = 'waiting' ORDER BY created_at LIMIT 10;
   ```

   Many attempts: follow [PaymentsFailing](PaymentsFailing.md). If only one order keeps failing, the problem is that order.
3. Few attempts? The worker is running but too slow, or stuck on one order. Look at how fast it's going:

   ```sql
   SELECT date_trunc('minute', paid_at) AS minute, count(*) FROM orders
   WHERE paid_at > now() - interval '10 minutes' GROUP BY 1 ORDER BY 1;
   ```

4. Still paying, just slowly? Run a second worker: `docker compose up -d --scale worker=2`. They don't take each other's orders.

**It's fixed when** nothing in that list is more than a minute old.
