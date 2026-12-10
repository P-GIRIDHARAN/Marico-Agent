"""Business logic: who to call, when, what to recommend, how much, when to cross-sell,
when to escalate. Pure functions over DataStore; every number is explainable.
"""
from __future__ import annotations

import datetime as dt
import math

from .data import SNAPSHOT_DATE, DataStore

# ---------------------------------------------------------------- tunables
DUE_THRESHOLD = 0.8          # call when days since order >= 80% of the retailer's cycle
PREFERRED_BRAND_BOOST = 1.15
MAX_PITCH_ITEMS = 2          # items pitched in the opening (keeps the call short)
MAX_RECOS = 3
LOW_STOCK_UNITS = 15
UNCLEAR_LIMIT = 2            # failed understanding attempts before offering a human
MAX_OOS_SUBS = 1             # out-of-stock regulars the agent proactively offers a substitute for, per call
PRODUCTS_PER_BRAND = 2       # products suggested when a new outlet picks a brand
MIN_PEERS = 5                # similar shops needed before peer popularity is trusted
# A different product can stand in for an out-of-stock one only within these categories (one oil for
# another). 'Foods' and 'Personal care' mix unrelated items (honey vs oats, deodorant vs hair gel), so
# there the only substitute offered is another pack size of the same product.
SUBSTITUTABLE_CATEGORIES = {"Coconut oil", "Edible oil"}
STARTER_QTY = {"P001": 6, "P006": 6, "P007": 1, "P009": 4, "P010": 2, "P012": 4, "P013": 6,
               "P014": 6, "P015": 6}

CROSS_SELL_MAP = {
    # Cross_Sell_Opportunity text -> ordered candidate SKUs and the pitch reason key
    "Saffola Gold replenishment": (["P006", "P007"], "xs_saffola_gold"),
    "Parachute 200 ml to 500 ml trade-up": (["P001"], "xs_tradeup"),
    "Livon / Set Wet personal care cross-sell": (["P013", "P012", "P014", "P015"], "xs_personal_care"),
    "Saffola Oats cross-sell": (["P009", "P010"], "xs_oats"),
}

HONORIFIC_SURNAMES = {"Sharma", "Gupta", "Patel", "Kumar", "Mohammed"}


def address_name(retailer: dict) -> str:
    """How the agent addresses the retailer: 'Sharma ji' when the store carries a surname,
    otherwise '' (templates then fall back to a neutral 'ji')."""
    first = retailer["Retailer_Name"].split()[0]
    return f"{first} ji" if first in HONORIFIC_SURNAMES else ""


def suggested_qty(h: dict, freq_days: int, available: int, moq: int = 1) -> int:
    """Cycle demand (avg monthly x cycle/30) blended 70/30 with the last order, capped at stock.

    Example: avg 6/month, 28-day cycle, last order 6 -> 0.7*5.6 + 0.3*6 = 5.7 -> 6.
    """
    cycle_demand = h["Average_Monthly_Quantity_Units"] * max(freq_days, 7) / 30
    q = round(0.7 * cycle_demand + 0.3 * h["Last_Order_Quantity_Units"])
    q = max(q, moq, 1)
    return min(q, available) if available > 0 else 0


def recommendations(store: DataStore, rid: str, k: int = MAX_RECOS) -> list[dict]:
    """Due SKUs ranked by expected value, preferred brands boosted, out-of-stock dropped."""
    r, p = store.retailer(rid), store.prefs(rid)
    freq = int(p.get("Purchase_Frequency_Days") or 30)
    preferred = {b.strip().lower() for b in (p.get("Preferred_Brands") or "").split(",")}
    out = []
    for h in store.retailer_history(rid):
        prod = store.product(h["SKU_ID"])
        st = store.stock(r["Distributor_ID"], h["SKU_ID"])
        due_ratio = h["Days_Since_Last_Order"] / freq
        qty = suggested_qty(h, freq, st["available"], prod["MOQ_Units"])
        item = {
            "sku": h["SKU_ID"], "name": f"{prod['Product_Name']} {prod['Pack_Size']}",
            "brand": prod["Brand"], "last_qty": h["Last_Order_Quantity_Units"],
            "prev_qty": h["Previous_Order_Quantity_Units"],
            "avg_monthly": h["Average_Monthly_Quantity_Units"],
            "days_since": h["Days_Since_Last_Order"], "due_ratio": round(due_ratio, 2),
            "suggested_qty": qty, "available": st["available"], "stock_status": st["status"],
            "price": prod["Distributor_Billing_Price_INR"],
            "preferred_brand": prod["Brand"].lower() in preferred,
        }
        if due_ratio < DUE_THRESHOLD or st["available"] <= 0 or qty <= 0:
            item["excluded"] = ("not due yet" if due_ratio < DUE_THRESHOLD else "out of stock at distributor")
            continue
        score = qty * prod["Distributor_Billing_Price_INR"] * min(due_ratio, 2.0)
        if item["preferred_brand"]:
            score *= PREFERRED_BRAND_BOOST
        item["score"] = round(score)
        item["reason"] = (f"{h['Days_Since_Last_Order']} days since last order vs {freq}-day cycle; "
                          f"avg {h['Average_Monthly_Quantity_Units']}/month; last {h['Last_Order_Quantity_Units']}")
        out.append(item)
    out.sort(key=lambda x: -x["score"])
    return out[:k]


def cross_sell(store: DataStore, rid: str, exclude: set[str] | None = None,
               order_skus: set[str] | None = None) -> dict | None:
    """One contextual cross-sell from the Retailer_Preferences opportunity, if it is valid now."""
    exclude, order_skus = exclude or set(), order_skus or set()
    r, p = store.retailer(rid), store.prefs(rid)
    opp = p.get("Cross_Sell_Opportunity") or ""
    if opp not in CROSS_SELL_MAP:
        return None
    candidates, key = CROSS_SELL_MAP[opp]
    hist = {h["SKU_ID"]: h for h in store.retailer_history(rid)}
    freq = int(p.get("Purchase_Frequency_Days") or 30)
    if key == "xs_saffola_gold":  # replenish the pack the retailer actually buys
        candidates = sorted(candidates, key=lambda s: s not in hist)
    if key == "xs_tradeup" and not ({"P002"} & (set(hist) | order_skus)):
        return None
    for sku in candidates:
        if sku in exclude or sku in order_skus:
            continue
        st = store.stock(r["Distributor_ID"], sku)
        if st["available"] <= 0:
            continue
        prod = store.product(sku)
        if sku in hist:
            qty = suggested_qty(hist[sku], freq, st["available"], prod["MOQ_Units"])
        else:
            qty = min(STARTER_QTY.get(sku, 3), st["available"])
        return {"sku": sku, "qty": qty, "key": key, "opportunity": opp,
                "name": f"{prod['Product_Name']} {prod['Pack_Size']}",
                "price": prod["Distributor_Billing_Price_INR"], "in_history": sku in hist}
    return None


def alternatives(store: DataStore, distributor_id: str, sku: str) -> list[dict]:
    """In-stock alternatives for an unavailable SKU: same product other size, then same category+brand."""
    prod = store.product(sku)
    same_name, same_cat = [], []
    for s, p in store.products.items():
        if s == sku:
            continue
        st = store.stock(distributor_id, s)
        if st["available"] <= 0:
            continue
        entry = {"sku": s, "name": f"{p['Product_Name']} {p['Pack_Size']}", "available": st["available"],
                 "price": p["Distributor_Billing_Price_INR"]}
        if p["Product_Name"] == prod["Product_Name"]:
            same_name.append(entry)
        elif p["Category"] == prod["Category"] and p["Brand"] == prod["Brand"]:
            same_cat.append(entry)
    return (same_name + same_cat)[:2]


def equivalent_qty(store: DataStore, from_sku: str, to_sku: str, qty: int, available: int) -> int:
    """Substitute quantity: same volume when both packs are measured in the same unit
    (9 x 200 ml -> 4 x 500 ml), otherwise the same count. Capped at stock, at least 1."""
    from .nlu import size_of
    try:
        u1, s1 = size_of(store.product(from_sku))
        u2, s2 = size_of(store.product(to_sku))
        q = round(qty * s1 / s2) if u1 == u2 and s2 else qty
    except Exception:
        q = qty
    return max(1, min(int(q), available))


def unavailable_regulars(store: DataStore, rid: str) -> list[dict]:
    """Products this retailer buys that are out of stock at its distributor, each with the
    in-stock substitute the agent should offer instead (most overdue first)."""
    r, p = store.retailer(rid), store.prefs(rid)
    freq = int(p.get("Purchase_Frequency_Days") or 30)
    did = r["Distributor_ID"]
    out = []
    for h in store.retailer_history(rid):
        sku = h["SKU_ID"]
        if store.stock(did, sku)["available"] > 0:
            continue
        prod = store.product(sku)
        alts = [a for a in alternatives(store, did, sku)
                if store.product(a["sku"])["Product_Name"] == prod["Product_Name"]
                or prod["Category"] in SUBSTITUTABLE_CATEGORIES]
        alts = [{**a, "qty": equivalent_qty(store, sku, a["sku"], h["Last_Order_Quantity_Units"], a["available"])}
                for a in alts]
        alt = alts[0] if alts else None
        due_ratio = h["Days_Since_Last_Order"] / freq
        out.append({"sku": sku, "name": f"{prod['Product_Name']} {prod['Pack_Size']}", "brand": prod["Brand"],
                    "last_qty": h["Last_Order_Quantity_Units"], "due_ratio": round(due_ratio, 2),
                    "due": due_ratio >= DUE_THRESHOLD, "alternative": alt, "alternatives": alts})
    out.sort(key=lambda x: (not x["due"], -x["due_ratio"]))
    return out


def peers(store: DataStore, rid: str) -> list[str]:
    """Similar shops: same outlet type and segment; widened to outlet type, then everyone, if too few."""
    r = store.retailer(rid)
    for keys in (("Outlet_Type", "Retailer_Segment"), ("Outlet_Type",), ()):
        ids = [x for x, o in store.retailers.items()
               if x != rid and store.retailer_history(x) and all(o[k] == r[k] for k in keys)]
        if len(ids) >= MIN_PEERS or not keys:
            return ids
    return []


def brand_suggestions(store: DataStore, rid: str, per_brand: int = PRODUCTS_PER_BRAND) -> list[dict]:
    """For a shop with no purchase history: brands in the order to suggest them (its stated preferred
    brands first, then by how much similar shops buy), each with its best-selling in-stock products
    and a starter quantity (what similar shops typically order, capped at stock)."""
    r, p = store.retailer(rid), store.prefs(rid)
    did = r["Distributor_ID"]
    peer_ids = peers(store, rid)
    pop, buyers, last_qtys = {}, {}, {}
    for x in peer_ids:
        for h in store.retailer_history(x):
            sku = h["SKU_ID"]
            price = store.product(sku)["Distributor_Billing_Price_INR"]
            pop[sku] = pop.get(sku, 0) + h["Average_Monthly_Quantity_Units"] * price
            buyers[sku] = buyers.get(sku, 0) + 1
            last_qtys.setdefault(sku, []).append(h["Last_Order_Quantity_Units"])
    preferred = [b.strip().lower() for b in (p.get("Preferred_Brands") or "").split(",") if b.strip()]
    by_brand: dict[str, list[str]] = {}
    for sku, prod in store.products.items():
        by_brand.setdefault(prod["Brand"], []).append(sku)
    brand_score = {b: sum(pop.get(s, 0) for s in skus) for b, skus in by_brand.items()}
    order = sorted(by_brand, key=lambda b: (b.lower() not in preferred, -brand_score[b]))
    out = []
    for b in order:
        items = []
        for sku in sorted(by_brand[b], key=lambda s: -pop.get(s, 0)):
            st = store.stock(did, sku)
            if st["available"] <= 0:
                continue
            prod = store.product(sku)
            qs = sorted(last_qtys.get(sku, []))
            typical = qs[len(qs) // 2] if qs else STARTER_QTY.get(sku, 3)
            items.append({"sku": sku, "name": f"{prod['Product_Name']} {prod['Pack_Size']}",
                          "price": prod["Distributor_Billing_Price_INR"], "mrp": prod["MRP_INR"],
                          "available": st["available"], "qty": max(1, min(typical, st["available"])),
                          "reason": f"bought by {buyers.get(sku, 0)} of {len(peer_ids)} similar shops"})
        if items:
            out.append({"brand": b, "preferred": b.lower() in preferred, "products": items[:per_brand],
                        "in_stock_products": len(items)})
    return out


def retailer_due(store: DataStore, rid: str) -> dict:
    p = store.prefs(rid)
    freq = int(p.get("Purchase_Frequency_Days") or 30)
    days = min((h["Days_Since_Last_Order"] for h in store.retailer_history(rid)), default=999)
    return {"days_since_any_order": days, "cycle_days": freq, "due_ratio": round(days / freq, 2)}


def call_plan(store: DataStore, rid: str, records=None) -> dict:
    """Everything the agent needs before dialling. Also used to explain decisions in the UI."""
    r, p = store.retailer(rid), store.prefs(rid)
    warnings, eligible = [], True
    dnc = (p.get("Do_Not_Call_Flag") == "Yes") or (records is not None and records.is_dnc(rid))
    if dnc:
        eligible = False
        warnings.append("Do-Not-Call flag set: do not dial.")
    if p.get("Preferred_Language") and p["Preferred_Language"] != r["Preferred_Language"]:
        warnings.append("Language differs between master and preferences; using preferences.")
    new_outlet = not store.retailer_history(rid)
    recos = recommendations(store, rid)
    due = retailer_due(store, rid)
    if new_outlet:
        warnings.append("New outlet: no purchase history. The agent introduces brands, then products within them.")
    elif not recos:
        warnings.append("No SKU is due or in stock; low priority.")
    unavailable = unavailable_regulars(store, rid)
    for u in unavailable:
        alt = u["alternative"]
        warnings.append(f"{u['name']} ({u['sku']}) is out of stock at the distributor"
                        + (f"; substitute: {alt['name']} × {alt['qty']}" if alt else "; no in-stock substitute"))
    brands = brand_suggestions(store, rid) if new_outlet else []
    xs = cross_sell(store, rid, order_skus={x["sku"] for x in recos[:MAX_PITCH_ITEMS]})
    value = sum(x["suggested_qty"] * x["price"] for x in recos)
    typical = p.get("Typical_Order_Value_INR") or 1
    if new_outlet:  # no history to value: expect a starter order from the first two brands
        value = sum(i["qty"] * i["price"] for b in brands[:2] for i in b["products"])
    # Due when the shop's last visit is >= 80% of its cycle OR overdue SKUs already add up to
    # at least half a typical order (SKU-level replenishment need).
    due["due_value_share"] = round(value / typical, 2)
    due["is_due"] = due["due_ratio"] >= DUE_THRESHOLD or value >= 0.5 * typical or new_outlet
    # Priority = expected order value (INR '00s) x urgency (avg due ratio of pitched SKUs, capped);
    # a new outlet gets urgency 1 (a first order is worth a call, but not ahead of overdue regulars)
    urgency = min(sum(x["due_ratio"] for x in recos) / len(recos), 2.0) if recos else (1.0 if new_outlet else 0)
    priority = round(value / 100 * urgency, 1)
    return {
        "retailer_id": rid, "retailer_name": r["Retailer_Name"], "address_as": address_name(r),
        "city": r["City"], "state": r["State"], "distributor_id": r["Distributor_ID"],
        "language": p.get("Preferred_Language") or r["Preferred_Language"],
        "outlet_type": r["Outlet_Type"], "segment": r["Retailer_Segment"],
        "calling_window": p.get("Preferred_Calling_Window"),
        "preferred_brands": p.get("Preferred_Brands"),
        "typical_order_value": p.get("Typical_Order_Value_INR"),
        "eligible": eligible, "do_not_call": dnc, "due": due, "priority": priority,
        "recommendations": recos, "pitch": recos[:MAX_PITCH_ITEMS], "cross_sell": xs,
        "new_outlet": new_outlet, "unavailable": unavailable, "brand_suggestions": brands,
        "expected_order_value": value, "warnings": warnings,
    }


def call_list(store: DataStore, records=None, limit: int | None = None) -> list[dict]:
    """Today's dialling list: eligible, due retailers, sorted by calling window then priority.
    Pending callbacks are inserted at the requested hour."""
    rows = []
    callbacks = {c["retailer_id"]: c for c in (records.list("callbacks") if records else [])}
    for rid in store.retailers:
        plan = call_plan(store, rid, records)
        if not plan["eligible"]:
            continue
        cb = callbacks.get(rid)
        if not cb and not plan["new_outlet"] and (not plan["due"]["is_due"] or not plan["recommendations"]):
            continue
        window = plan["calling_window"] or "10:00-12:00"
        slot = f"{cb['callback_hour']:02d}:00 (callback)" if cb and cb.get("callback_hour") else window
        rows.append({"retailer_id": rid, "name": plan["retailer_name"], "city": plan["city"],
                     "language": plan["language"], "slot": slot, "priority": plan["priority"],
                     "due_ratio": plan["due"]["due_ratio"], "expected_value": plan["expected_order_value"],
                     "callback": bool(cb)})
    rows.sort(key=lambda x: (x["slot"], -x["priority"]))
    return rows[:limit] if limit else rows


def callback_time(prefs: dict, parsed: dict) -> dict:
    """Resolve a callback request into a concrete slot (uses the preferred window if no time given)."""
    hour = parsed.get("hour")
    if hour is None:
        win = prefs.get("Preferred_Calling_Window") or "17:00-19:00"
        hour = int(win.split("-")[0].split(":")[0])
    day = parsed.get("day", "today")
    base = SNAPSHOT_DATE + {"today": dt.timedelta(0), "tomorrow": dt.timedelta(1),
                            "next_week": dt.timedelta(7)}.get(day, dt.timedelta(0))
    return {"callback_date": base.isoformat(), "callback_hour": hour}


def per_100(product: dict) -> float:
    import re
    m = re.match(r"([\d\.]+)\s*(\w+)", product["Pack_Size"].lower())
    v = float(m.group(1)) * (1000 if m.group(2) in ("litre", "l", "kg") else 1)
    return product["Distributor_Billing_Price_INR"] / v * 100


def round_half(x: float) -> int:
    return int(math.floor(x + 0.5))
