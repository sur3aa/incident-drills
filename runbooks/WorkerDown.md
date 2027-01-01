# WorkerDown

**What customers see:** nothing yet. Orders are accepted, but nobody is charged, so this is easy to miss.

1. `docker compose ps -a worker`. Read the status carefully: `Up (Paused)` is not the same as `Up`.
2. Paused: `docker compose unpause worker`. Stopped: read `docker compose logs --tail 50 worker`, then `docker compose up -d worker`.

**It's fixed when** the number below falls to zero:

```sql
SELECT count(*), min(created_at) FROM orders WHERE status = 'waiting';
```

There's nothing to repair by hand. The worker starts with the order that has waited longest.
