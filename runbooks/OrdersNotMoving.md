# OrdersNotMoving

**What it means:** a payment should have been tried more than 20 seconds ago and wasn't. This is the safety net. It doesn't say why.

1. Is another alert firing? Follow that one. This is a symptom of it.
2. No other alert? The worker is running but too slow, or stuck on one order. Look at how fast it's going:

   ```sql
   SELECT date_trunc('minute', paid_at) AS minute, count(*) FROM orders
   WHERE paid_at > now() - interval '10 minutes' GROUP BY 1 ORDER BY 1;
   ```

3. Still paying, just slowly? Run a second worker: `docker compose up -d --scale worker=2`. They don't take each other's orders.

**It's fixed when** no payment is overdue.
