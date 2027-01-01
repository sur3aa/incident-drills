# DatabaseBlocked

**What customers see:** the same as when the database is down, but it isn't down. Restarting it would hide the cause.

1. Find who is holding the lock, and for how long:

   ```sql
   SELECT holder.pid, holder.usename, holder.application_name, holder.state,
          now() - holder.xact_start AS open_for, left(holder.query, 80) AS last_query,
          count(*) AS stuck_behind_it
   FROM pg_stat_activity waiting
   JOIN LATERAL unnest(pg_blocking_pids(waiting.pid)) AS b(pid) ON true
   JOIN pg_stat_activity holder ON holder.pid = b.pid
   GROUP BY 1, 2, 3, 4, 5, 6 ORDER BY open_for DESC;
   ```

2. Ask that person to finish or cancel. `idle in transaction` usually means somebody typed `BEGIN` and walked away.
3. Nobody answers? End that one connection: `SELECT pg_terminate_backend(<pid>);`. Their unfinished change is undone.

**It's fixed when** the query in step 1 returns nothing.

**Afterwards:** `idle_in_transaction_session_timeout` stops this from happening again.
