# ApiDown

**What customers see:** the site doesn't answer. No orders come in.

1. Is it running? `docker compose ps -a api`
2. Why did it stop? `docker compose logs --tail 50 api`. At start it waits 30 seconds for the database, so look for a database error first.
3. Start it: `docker compose up -d api`

**It's fixed when** `curl -i localhost:8000/metrics` answers 200 and the alert clears.

Orders accepted before it stopped are safe in the database, and the worker carries on charging for them.
