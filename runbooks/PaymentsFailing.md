# PaymentsFailing

**What customers see:** nothing. Their order is saved and we keep trying.

1. What's the error? `docker compose logs --tail 200 worker | grep payment_failed`
2. `HTTPStatusError`: the payment company answered with an error. Check their status page and open a ticket with them.
   `ConnectError` or `ReadTimeout`: we can't reach them. Check our network and DNS first.
3. Leave the worker running. It waits longer after each failure, up to a minute, so it isn't making things worse.

**It's fixed when** the alert clears. Payments then catch up within about a minute, because that's the longest wait.

**Don't** mark orders as paid by hand.
