"""Order state machine. The only way anything gets into an order.

States: draft -> read_back -> confirmed  (or cancelled)
Any change after a read-back sends the order back to draft, so the retailer must
hear and approve the full corrected summary again before it can be confirmed.
"""
from __future__ import annotations

import datetime as dt
import uuid

from .data import DataStore


class OrderError(Exception):
    def __init__(self, code: str, message: str, **data):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data

    def to_dict(self):
        return {"error": self.code, "message": self.message, **self.data}


class Order:
    def __init__(self, store: DataStore, retailer: dict, call_id: str):
        self.store, self.retailer, self.call_id = store, retailer, call_id
        self.lines: dict[str, int] = {}
        self.status = "draft"
        self.history: list[dict] = []   # audit trail of every change

    # ---- validation ----------------------------------------------------------
    def _validate(self, sku: str, qty) -> int:
        prod = self.store.product(sku)
        if not prod:
            raise OrderError("unknown_sku", f"SKU {sku} is not in the catalogue")
        if not isinstance(qty, int) or isinstance(qty, bool):
            if isinstance(qty, float) and qty.is_integer():
                qty = int(qty)
            else:
                raise OrderError("invalid_qty", "Quantity must be a whole number of selling units")
        if qty < prod["MOQ_Units"]:
            raise OrderError("below_moq", f"Minimum order is {prod['MOQ_Units']}", moq=prod["MOQ_Units"])
        st = self.store.stock(self.retailer["Distributor_ID"], sku)
        if st["available"] <= 0:
            raise OrderError("out_of_stock", f"{sku} is out of stock at {self.retailer['Distributor_ID']}",
                             sku=sku, available=0)
        if qty > st["available"]:
            raise OrderError("exceeds_stock", f"Only {st['available']} units available",
                             sku=sku, available=st["available"], requested=qty)
        return qty

    def _touch(self, action, sku, qty):
        if self.status == "confirmed":
            raise OrderError("already_confirmed", "Order already confirmed; start a new order")
        if self.status == "read_back":
            self.status = "draft"
        self.history.append({"t": dt.datetime.now().isoformat(timespec="seconds"),
                             "action": action, "sku": sku, "qty": qty})

    # ---- mutations -----------------------------------------------------------
    def set_qty(self, sku: str, qty: int) -> dict:
        qty = self._validate(sku, qty)
        self._touch("set", sku, qty)
        self.lines[sku] = qty
        return self.line(sku)

    def add_qty(self, sku: str, delta: int) -> dict:
        return self.set_qty(sku, self.lines.get(sku, 0) + int(delta))

    def remove(self, sku: str) -> bool:
        if sku in self.lines:
            self._touch("remove", sku, 0)
            del self.lines[sku]
            return True
        return False

    def cancel(self):
        self.status = "cancelled"

    # ---- views ---------------------------------------------------------------
    def line(self, sku: str) -> dict:
        p = self.store.product(sku)
        q = self.lines[sku]
        return {"sku_id": sku, "brand": p["Brand"], "product_name": p["Product_Name"],
                "pack_size": p["Pack_Size"], "selling_unit": p["Selling_Unit"], "quantity_units": q,
                "unit_price_inr": p["Distributor_Billing_Price_INR"], "mrp_inr": p["MRP_INR"],
                "line_value_inr": q * p["Distributor_Billing_Price_INR"]}

    def summary(self) -> dict:
        lines = [self.line(s) for s in self.lines]
        return {"status": self.status, "lines": lines,
                "total_units": sum(l["quantity_units"] for l in lines),
                "order_value_inr": sum(l["line_value_inr"] for l in lines)}

    def read_back(self) -> dict:
        if not self.lines:
            raise OrderError("empty_order", "Nothing in the order yet")
        if self.status != "confirmed":
            self.status = "read_back"
        return self.summary()

    def confirm(self, confirmation_utterance: str, language: str = "hi") -> dict:
        """Requires a read-back of the CURRENT order first. Re-validates stock, reserves it,
        and returns the OMS-ready order record."""
        if self.status != "read_back":
            raise OrderError("not_read_back", "Read back the full current order and get a yes first")
        for sku, q in self.lines.items():
            self._validate(sku, q)
        for sku, q in self.lines.items():
            self.store.reserve_stock(self.retailer["Distributor_ID"], sku, q)
        self.status = "confirmed"
        s = self.summary()
        return {
            "order_id": "ORD-" + dt.date.today().strftime("%y%m%d") + "-" + uuid.uuid4().hex[:6].upper(),
            "created_at": dt.datetime.now().isoformat(timespec="seconds"),
            "channel": "ai_voice_agent", "call_id": self.call_id,
            "retailer_id": self.retailer["Retailer_ID"], "retailer_name": self.retailer["Retailer_Name"],
            "distributor_id": self.retailer["Distributor_ID"], "language": language,
            "lines": s["lines"], "total_units": s["total_units"], "order_value_inr": s["order_value_inr"],
            "pricing_basis": "Distributor_Billing_Price_INR", "discount_inr": 0,
            "confirmation_status": "CONFIRMED", "confirmation_utterance": confirmation_utterance,
            "change_log": self.history,
        }
