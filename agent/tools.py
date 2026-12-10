"""The agent's tools. BOTH the LLM agent and the rule-based agent act only through these,
so every business rule (stock caps, SKU/unit validation, read-back before confirmation,
no discounts, DNC) is enforced in code, not left to the language model.
"""
from __future__ import annotations

import datetime as dt
import uuid

from core import nlu, rules
from core.data import DataStore
from core.order import Order, OrderError
from core.records import RecordStore


class CallSession:
    def __init__(self, store: DataStore, records: RecordStore, retailer_id: str, mode: str = "rule"):
        self.store, self.records, self.mode = store, records, mode
        self.retailer = store.identify(retailer_id)
        if not self.retailer:
            raise ValueError(f"Unknown retailer {retailer_id}")
        self.rid = self.retailer["Retailer_ID"]
        self.call_id = "CALL-" + uuid.uuid4().hex[:8].upper()
        self.plan = rules.call_plan(store, self.rid, records)
        self.order = Order(store, self.retailer, self.call_id)
        self.preferred_language = self.plan["language"]
        self.lang = "hi"                 # reply language for rule mode: 'hi' (Hinglish) / 'en'
        self.transcript: list[dict] = []
        self.events: list[dict] = []     # tool calls, shown in the console
        self.ended = False
        self.outcome: str | None = None
        self.identity_verified = False
        self.cross_sell_offered = False
        self.started_at = dt.datetime.now().isoformat(timespec="seconds")
        self.tools = Tools(self)

    def log(self, role: str, text: str, **extra):
        self.transcript.append({"role": role, "text": text,
                                "t": dt.datetime.now().isoformat(timespec="seconds"), **extra})

    def event(self, name: str, args: dict, result):
        self.events.append({"tool": name, "args": args, "result": result,
                            "t": dt.datetime.now().isoformat(timespec="seconds")})

    def state(self) -> dict:
        return {
            "call_id": self.call_id, "retailer_id": self.rid, "mode": self.mode,
            "lang": self.lang, "ended": self.ended, "outcome": self.outcome,
            "identity_verified": self.identity_verified,
            "order": self.order.summary(), "transcript": self.transcript, "events": self.events,
            "records": self.records.for_call(self.call_id),
        }

    def close(self, outcome: str):
        if self.ended:
            return
        self.ended, self.outcome = True, outcome
        self.records.add("calls", {
            "call_id": self.call_id, "retailer_id": self.rid, "mode": self.mode,
            "started_at": self.started_at, "outcome": outcome,
            "order_value_inr": self.order.summary()["order_value_inr"] if self.order.status == "confirmed" else 0,
            "turns": len(self.transcript), "language_used": self.lang,
        })


class Tools:
    """Callable tool layer. Every method returns a JSON-serialisable dict."""

    def __init__(self, s: CallSession):
        self.s = s

    def _wrap(self, name, args, fn):
        try:
            res = fn()
        except OrderError as e:
            res = {"ok": False, **e.to_dict()}
        self.s.event(name, args, res)
        return res

    # --- context ---------------------------------------------------------------
    def get_call_plan(self):
        return self._wrap("get_call_plan", {}, lambda: {"ok": True, **self.s.plan})

    def verify_identity(self, confirmed: bool):
        def f():
            self.s.identity_verified = bool(confirmed)
            return {"ok": True, "identity_verified": self.s.identity_verified}
        return self._wrap("verify_identity", {"confirmed": confirmed}, f)

    def get_purchase_history(self):
        def f():
            if not self.s.identity_verified:
                return {"ok": False, "error": "identity_not_verified",
                        "message": "Confirm you are speaking to the retailer before discussing history"}
            rows = []
            for h in self.s.store.retailer_history(self.s.rid):
                p = self.s.store.product(h["SKU_ID"])
                rows.append({"sku": h["SKU_ID"], "name": f"{p['Product_Name']} {p['Pack_Size']}",
                             "last_qty": h["Last_Order_Quantity_Units"],
                             "previous_qty": h["Previous_Order_Quantity_Units"],
                             "avg_monthly": h["Average_Monthly_Quantity_Units"],
                             "days_since": h["Days_Since_Last_Order"], "last_order_date": h["Order_Date"]})
            return {"ok": True, "history": rows}
        return self._wrap("get_purchase_history", {}, f)

    # --- catalogue -------------------------------------------------------------
    def search_products(self, query: str):
        def f():
            ms = nlu.parse_items(query, self.s.store.products)
            skus = []
            for m in ms:
                skus += [c for c in m.candidates if c not in skus]
            if not skus:  # fallback: substring search
                q = query.lower()
                skus = [k for k, p in self.s.store.products.items()
                        if q in f"{p['Brand']} {p['Product_Name']} {p['Pack_Size']}".lower()]
            return {"ok": True, "matches": [self._info(k) for k in skus],
                    "ambiguous": len(skus) > 1,
                    "note": "If more than one match, ask the retailer which pack size/variant." if len(skus) > 1 else ""}
        return self._wrap("search_products", {"query": query}, f)

    def _info(self, sku):
        p = self.s.store.product(sku)
        st = self.s.store.stock(self.s.retailer["Distributor_ID"], sku)
        return {"sku": sku, "brand": p["Brand"], "name": p["Product_Name"], "pack_size": p["Pack_Size"],
                "selling_unit": p["Selling_Unit"], "mrp_inr": p["MRP_INR"],
                "billing_price_inr": p["Distributor_Billing_Price_INR"], "moq_units": p["MOQ_Units"],
                "available_units": st["available"], "stock_status": st["status"]}

    def get_product_info(self, sku_id: str):
        def f():
            if not self.s.store.product(sku_id):
                return {"ok": False, "error": "unknown_sku"}
            return {"ok": True, **self._info(sku_id)}
        return self._wrap("get_product_info", {"sku_id": sku_id}, f)

    def check_stock(self, sku_id: str):
        def f():
            info = self._info(sku_id)
            alts = rules.alternatives(self.s.store, self.s.retailer["Distributor_ID"], sku_id) \
                if info["available_units"] <= 0 else []
            return {"ok": True, "sku": sku_id, "available_units": info["available_units"],
                    "stock_status": info["stock_status"], "in_stock_alternatives": alts}
        return self._wrap("check_stock", {"sku_id": sku_id}, f)

    # --- order -----------------------------------------------------------------
    def set_item_quantity(self, sku_id: str, quantity: int, unit: str = "units"):
        def f():
            if unit and unit.lower() not in ("units", "unit", "piece", "pieces", "pcs", "packs", "pack",
                                             "sachet", "sachets", "bottles", "bottle", "1-litre pack",
                                             "5-litre pack"):
                return {"ok": False, "error": "unit_unclear",
                        "message": f"'{unit}' has no defined conversion to selling units. Ask the retailer "
                                   "how many pieces/packs they mean. Do not guess."}
            line = self.s.order.set_qty(sku_id, quantity)
            return {"ok": True, "line": line, "order": self.s.order.summary()}
        return self._wrap("set_item_quantity", {"sku_id": sku_id, "quantity": quantity, "unit": unit}, f)

    def remove_item(self, sku_id: str):
        return self._wrap("remove_item", {"sku_id": sku_id},
                          lambda: {"ok": True, "removed": self.s.order.remove(sku_id),
                                   "order": self.s.order.summary()})

    def read_back_order(self):
        return self._wrap("read_back_order", {}, lambda: {"ok": True, **self.s.order.read_back(),
                          "instruction": "Read every line and the total aloud, then ask for explicit confirmation."})

    def confirm_order(self, retailer_confirmation: str):
        def f():
            rec = self.s.order.confirm(retailer_confirmation, self.s.preferred_language)
            self.s.records.add("orders", rec)
            return {"ok": True, "order_id": rec["order_id"], "order_value_inr": rec["order_value_inr"]}
        return self._wrap("confirm_order", {"retailer_confirmation": retailer_confirmation}, f)

    def get_cross_sell(self):
        def f():
            xs = rules.cross_sell(self.s.store, self.s.rid, order_skus=set(self.s.order.lines))
            if self.s.cross_sell_offered:
                return {"ok": True, "cross_sell": None, "note": "Already offered once in this call."}
            return {"ok": True, "cross_sell": xs}
        return self._wrap("get_cross_sell", {}, f)

    def mark_cross_sell_offered(self):
        self.s.cross_sell_offered = True
        return {"ok": True}

    # --- outcomes / exceptions -------------------------------------------------
    def _add(self, kind, payload):
        return self.s.records.add(kind, {"call_id": self.s.call_id, "retailer_id": self.s.rid,
                                         "distributor_id": self.s.retailer["Distributor_ID"], **payload})

    def schedule_callback(self, requested_time_text: str, reason: str = "retailer_busy"):
        def f():
            parsed = nlu.parse_callback_time(requested_time_text or "")
            slot = rules.callback_time(self.s.store.prefs(self.s.rid), parsed)
            rec = self._add("callbacks", {"requested_time_text": requested_time_text, "reason": reason, **slot})
            return {"ok": True, "callback_id": rec["id"], **slot}
        return self._wrap("schedule_callback", {"requested_time_text": requested_time_text, "reason": reason}, f)

    def log_complaint(self, description: str, sku_id: str | None = None):
        def f():
            ctx = None
            if sku_id:
                h = self.s.store.history_for(self.s.rid, sku_id)
                if h:
                    ctx = {"sku_id": sku_id, "last_order_date": h["Order_Date"],
                           "last_order_qty_on_record": h["Last_Order_Quantity_Units"]}
            rec = self._add("complaints", {"description": description, "sku_id": sku_id,
                                           "record_context": ctx, "status": "OPEN", "sla_hours": 24})
            esc = self._add("escalations", {"reason": "complaint", "reference": rec["id"],
                                            "priority": "high", "assigned_to": "area_sales_representative"})
            return {"ok": True, "complaint_id": rec["id"], "escalation_id": esc["id"], "record_context": ctx}
        return self._wrap("log_complaint", {"description": description, "sku_id": sku_id}, f)

    def escalate_to_human(self, reason: str, priority: str = "normal"):
        def f():
            rec = self._add("escalations", {"reason": reason, "priority": priority,
                                            "assigned_to": "area_sales_representative",
                                            "callback_window": self.s.plan["calling_window"]})
            return {"ok": True, "escalation_id": rec["id"], "callback_window": self.s.plan["calling_window"]}
        return self._wrap("escalate_to_human", {"reason": reason, "priority": priority}, f)

    def mark_do_not_call(self, retailer_statement: str):
        def f():
            rec = self._add("dnc_requests", {"statement": retailer_statement})
            return {"ok": True, "dnc_id": rec["id"]}
        return self._wrap("mark_do_not_call", {"retailer_statement": retailer_statement}, f)

    def log_market_insight(self, insight: str, competitor: str | None = None):
        def f():
            rec = self._add("insights", {"insight": insight, "competitor": competitor,
                                         "city": self.s.retailer["City"]})
            return {"ok": True, "insight_id": rec["id"]}
        return self._wrap("log_market_insight", {"insight": insight, "competitor": competitor}, f)

    def log_wrong_party(self, statement: str):
        def f():
            rec = self._add("escalations", {"reason": "wrong_party_contact_data_check", "priority": "low",
                                            "statement": statement, "assigned_to": "master_data_team"})
            return {"ok": True, "escalation_id": rec["id"]}
        return self._wrap("log_wrong_party", {"statement": statement}, f)

    def end_call(self, outcome: str):
        def f():
            self.s.close(outcome)
            return {"ok": True, "outcome": outcome}
        return self._wrap("end_call", {"outcome": outcome}, f)


# JSON-schema tool specs for the LLM agent (provider-neutral)
TOOL_SPECS = [
    ("verify_identity", "Record whether the person on the phone confirmed they are the named retailer/shop. "
     "Call before discussing any purchase history.", {"confirmed": {"type": "boolean"}}, ["confirmed"]),
    ("get_purchase_history", "Retailer's past purchases (only after identity is verified).", {}, []),
    ("search_products", "Resolve what the retailer said (e.g. 'Parachute chhota', 'Saffola Gold 5 litre') to "
     "catalogue SKUs with price and stock. If several match, ask which one.",
     {"query": {"type": "string"}}, ["query"]),
    ("get_product_info", "Price (MRP and billing), pack size, unit and stock for one SKU.",
     {"sku_id": {"type": "string"}}, ["sku_id"]),
    ("check_stock", "Distributor stock for a SKU, with in-stock alternatives if it is unavailable.",
     {"sku_id": {"type": "string"}}, ["sku_id"]),
    ("set_item_quantity", "Add a SKU to the order or replace its quantity. quantity is in selling units "
     "(pieces/packs). unit = the unit the retailer used. Fails if above stock or unit is unclear (e.g. boxes).",
     {"sku_id": {"type": "string"}, "quantity": {"type": "integer"},
      "unit": {"type": "string", "description": "unit the retailer used, e.g. pieces, packs, boxes"}},
     ["sku_id", "quantity", "unit"]),
    ("remove_item", "Remove a SKU from the order.", {"sku_id": {"type": "string"}}, ["sku_id"]),
    ("get_cross_sell", "The one allowed cross-sell suggestion for this retailer right now (may be null).", {}, []),
    ("mark_cross_sell_offered", "Call right after you make the cross-sell suggestion.", {}, []),
    ("read_back_order", "Get the full current order to read aloud. Required before confirm_order; any change "
     "after this requires a new read-back.", {}, []),
    ("confirm_order", "Place the order. Only after read_back_order AND an explicit yes from the retailer.",
     {"retailer_confirmation": {"type": "string", "description": "the retailer's exact words of confirmation"}},
     ["retailer_confirmation"]),
    ("schedule_callback", "Retailer wants a call later.",
     {"requested_time_text": {"type": "string"}, "reason": {"type": "string"}}, ["requested_time_text"]),
    ("log_complaint", "Record a complaint about a previous order (also escalates to a human).",
     {"description": {"type": "string"}, "sku_id": {"type": "string"}}, ["description"]),
    ("escalate_to_human", "Hand over to a human sales representative (retailer asked, discount request, "
     "repeated misunderstanding, anything you cannot handle).",
     {"reason": {"type": "string"}, "priority": {"type": "string", "enum": ["low", "normal", "high"]}}, ["reason"]),
    ("mark_do_not_call", "Retailer asked not to be called again.",
     {"retailer_statement": {"type": "string"}}, ["retailer_statement"]),
    ("log_market_insight", "Useful market information (competitor promotion, demand trend).",
     {"insight": {"type": "string"}, "competitor": {"type": "string"}}, ["insight"]),
    ("log_wrong_party", "The person says this is not the named retailer / wrong number.",
     {"statement": {"type": "string"}}, ["statement"]),
    ("end_call", "End the call after your closing line.",
     {"outcome": {"type": "string", "enum": ["order_placed", "no_order", "callback", "escalated",
                                              "do_not_call", "wrong_party", "complaint"]}}, ["outcome"]),
]
