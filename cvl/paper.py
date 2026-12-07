"""Paper broker: simulated execution ONLY.

There is deliberately no code path from here to any real exchange order API.
Fills are simulated at the candidate price; every fill is written to
paper_trades and the audit log so STEP 2/3 can analyse them.
"""
from __future__ import annotations

import time

from .models import RiskDecision, SignalCandidate


class PaperBroker:
    def __init__(self, conn, balance_usdt: float):
        self.conn = conn
        self.balance = float(balance_usdt)

    def buy(self, cand: SignalCandidate, decision: RiskDecision) -> dict:
        if not decision.approved:
            raise ValueError("risk gate did not approve this candidate")
        notional = decision.position_notional_usdt
        if notional > self.balance:
            raise ValueError("insufficient paper balance")
        self.balance -= notional
        ts = int(time.time() * 1000)
        self.conn.execute(
            "INSERT INTO paper_trades (ts, symbol, side, qty, price, notional, note)"
            " VALUES (?,?,?,?,?,?,?)",
            (ts, cand.symbol, "BUY", decision.position_qty, cand.price, notional,
             "paper-only simulated fill"))
        self.conn.commit()
        from . import db as dbmod
        dbmod.audit(self.conn, "paper_buy", cand.symbol, cand.interval,
                    f"notional={notional}", {"decision": decision.to_dict()})
        return {"symbol": cand.symbol, "qty": decision.position_qty,
                "price": cand.price, "notional": notional,
                "remaining_balance": self.balance}
