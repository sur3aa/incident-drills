# DatabaseDown

**What customers see:** "Try again in a moment" on every order.

1. Is it running? `docker compose ps -a db`
2. Why not? `docker compose logs --tail 50 db`. A full disk and a wrong password look very different here.
3. Start it: `docker compose up -d db`

Don't restart the shop or the worker. Both reconnect by themselves.

**It's fixed when** the alert clears and `OrdersNotMoving` stays quiet for the next minute.

**Never** delete the database folder to "get it started again". Escalate instead.
