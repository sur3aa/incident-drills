"""Stands in for the payment company. The drills can make it fail or slow down."""
import time

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Pretend payment company")
state = {"mode": "ok"}
taken = {}


class Payment(BaseModel):
    order: str
    cents: int


@app.post("/pay")
def pay(payment: Payment):
    if state["mode"] == "down":
        raise HTTPException(503, "Payments are down")
    if state["mode"] == "slow":
        time.sleep(0.3)
    taken.setdefault(payment.order, payment.cents)
    return {"paid": True}


@app.put("/mode/{mode}")
def set_mode(mode: str):
    if mode not in ("ok", "down", "slow"):
        raise HTTPException(422, "ok, down or slow")
    state["mode"] = mode
    return state
