"""Structured outputs: orders (OMS-ready JSON + CSV), callbacks, complaints, escalations,
do-not-call requests, market insights and call logs. One JSONL file per record type.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KINDS = ["orders", "callbacks", "complaints", "escalations", "dnc_requests", "insights", "calls"]
PREFIX = {"orders": "ORD", "callbacks": "CB", "complaints": "CMP", "escalations": "ESC",
          "dnc_requests": "DNC", "insights": "INS", "calls": "CALL"}


class RecordStore:
    def __init__(self, out_dir: Path | str = ROOT / "outputs"):
        self.dir = Path(out_dir)
        (self.dir / "orders").mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _path(self, kind):
        return self.dir / f"{kind}.jsonl"

    def add(self, kind: str, payload: dict) -> dict:
        assert kind in KINDS, kind
        rec = dict(payload)
        rec.setdefault("id", f"{PREFIX[kind]}-{uuid.uuid4().hex[:6].upper()}")
        rec.setdefault("created_at", dt.datetime.now().isoformat(timespec="seconds"))
        with self._lock:
            with open(self._path(kind), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if kind == "orders":
                self._push_to_oms(rec)
        return rec

    def _push_to_oms(self, order: dict):
        """Mock distributor-OMS integration: one JSON file per order + a flat CSV feed."""
        (self.dir / "orders" / f"{order['order_id']}.json").write_text(
            json.dumps(order, indent=2, ensure_ascii=False), encoding="utf-8")
        csv_path = self.dir / "orders_oms_feed.csv"
        new = not csv_path.exists()
        with open(csv_path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["order_id", "created_at", "retailer_id", "distributor_id", "sku_id",
                            "quantity_units", "unit_price_inr", "line_value_inr", "order_value_inr",
                            "confirmation_status"])
            for l in order["lines"]:
                w.writerow([order["order_id"], order["created_at"], order["retailer_id"],
                            order["distributor_id"], l["sku_id"], l["quantity_units"],
                            l["unit_price_inr"], l["line_value_inr"], order["order_value_inr"],
                            order["confirmation_status"]])

    def list(self, kind: str) -> list[dict]:
        p = self._path(kind)
        if not p.exists():
            return []
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]

    def for_call(self, call_id: str) -> dict:
        return {k: [r for r in self.list(k) if r.get("call_id") == call_id] for k in KINDS if k != "calls"}

    def is_dnc(self, rid: str) -> bool:
        return any(r.get("retailer_id") == rid for r in self.list("dnc_requests"))

    def clear(self):
        for k in KINDS:
            if self._path(k).exists():
                self._path(k).unlink()
        for f in (self.dir / "orders").glob("*.json"):
            f.unlink()
        feed = self.dir / "orders_oms_feed.csv"
        if feed.exists():
            feed.unlink()
