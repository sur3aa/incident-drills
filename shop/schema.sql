CREATE TABLE IF NOT EXISTS orders (
    id          uuid PRIMARY KEY,
    item        text NOT NULL CHECK (item <> ''),
    cents       integer NOT NULL CHECK (cents > 0),
    status      text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'paid')),
    attempts    integer NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    next_try_at timestamptz NOT NULL DEFAULT now(),
    paid_at     timestamptz
);
CREATE INDEX IF NOT EXISTS orders_waiting ON orders (next_try_at) WHERE status = 'waiting';
