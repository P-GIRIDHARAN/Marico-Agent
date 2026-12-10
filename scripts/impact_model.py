"""Business impact + scale model. Data-derived inputs come from the workbook; everything else is
an explicit, editable assumption (replace with Marico actuals and vendor quotes).

    python scripts/impact_model.py          -> prints markdown, also used in docs/impact.md
"""
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import rules  # noqa: E402
from core.data import DataStore  # noqa: E402

A = {  # ---------------------------------------------------------------- assumptions
    "human_dials_per_day": 80,          # ~5 min per attempt incl. wrap-up, 7 productive hours
    "human_connect_rate": 0.55,         # calls at random times of day
    "human_conversion": 0.50,           # orders / connected calls
    "human_cost_per_day_inr": 1190,     # INR 22k CTC + 30% overhead / 24 working days
    "human_lines_per_order": 2.5,
    "ai_connect_rate": 0.65,            # called inside preferred window + 2 auto-retries
    "ai_conversion": 0.45,              # deliberately BELOW human in the base case
    "ai_cross_sell_accept": 0.25,       # share of orders that accept the one cross-sell
    "ai_cost_per_min_inr": 3.5,         # telephony + STT + TTS + LLM, blended (vendor quotes needed)
    "ai_connected_minutes": 2.5,
    "ai_unanswered_minutes": 0.5,
    "ai_escalation_rate": 0.08,         # calls handed to a human (complaints, requests)
    "human_cost_per_escalation_inr": 25,
    "calls_per_day_target": 500_000,
    "retry_overhead": 1.3,
    "avg_turn_seconds": 8,
    "rule_fastpath_share": 0.7,         # turns handled by the deterministic engine (yes/no/qty)
}


def data_inputs(store: DataStore):
    prefs = list(store.preferences.values())
    tov = statistics.mean(p["Typical_Order_Value_INR"] for p in prefs)
    windows = Counter(p["Preferred_Calling_Window"] for p in prefs)
    xs_vals, pitch_vals = [], []
    for rid in store.retailers:
        plan = rules.call_plan(store, rid)
        if plan["cross_sell"]:
            xs_vals.append(plan["cross_sell"]["qty"] * plan["cross_sell"]["price"])
        pitch_vals.append(sum(x["suggested_qty"] * x["price"] for x in plan["pitch"]))
    cl = rules.call_list(store)
    return {
        "typical_order_value": round(tov), "window_share": {k: v / len(prefs) for k, v in windows.items()},
        "retailers_with_cross_sell": len(xs_vals), "avg_cross_sell_value": round(statistics.mean(xs_vals)),
        "avg_pitch_value": round(statistics.mean(pitch_vals)), "due_today": len(cl),
        "dnc": sum(p["Do_Not_Call_Flag"] == "Yes" for p in prefs),
    }


def model():
    store = DataStore()
    d = data_inputs(store)
    aov_h = d["typical_order_value"]
    xs_uplift = A["ai_cross_sell_accept"] * d["avg_cross_sell_value"]
    aov_ai = aov_h + xs_uplift
    # human
    h_orders = A["human_dials_per_day"] * A["human_connect_rate"] * A["human_conversion"]
    h_cpo = A["human_cost_per_day_inr"] / h_orders
    # AI, per 1,000 dials
    conn = 1000 * A["ai_connect_rate"]
    orders = conn * A["ai_conversion"]
    minutes = conn * A["ai_connected_minutes"] + (1000 - conn) * A["ai_unanswered_minutes"]
    cost = minutes * A["ai_cost_per_min_inr"] + conn * A["ai_escalation_rate"] * A["human_cost_per_escalation_inr"]
    ai_cpo = cost / orders
    # scale
    N = A["calls_per_day_target"]
    peak_share = max(d["window_share"].values())
    peak_window_min = 120
    handle_min = A["ai_connect_rate"] * A["ai_connected_minutes"] + (1 - A["ai_connect_rate"]) * A["ai_unanswered_minutes"] + 0.3
    concurrent = N * peak_share * handle_min / peak_window_min * A["retry_overhead"]
    llm_rps = concurrent * A["ai_connect_rate"] / A["avg_turn_seconds"] * (1 - A["rule_fastpath_share"])
    day_minutes = N * (A["ai_connect_rate"] * A["ai_connected_minutes"] + (1 - A["ai_connect_rate"]) * A["ai_unanswered_minutes"])
    day_cost = day_minutes * A["ai_cost_per_min_inr"] + \
        N * A["ai_connect_rate"] * A["ai_escalation_rate"] * A["human_cost_per_escalation_inr"]
    day_orders = N * A["ai_connect_rate"] * A["ai_conversion"]
    return d, {
        "aov_h": aov_h, "aov_ai": round(aov_ai), "xs_uplift": round(xs_uplift),
        "h_orders": h_orders, "h_cpo": h_cpo, "ai_cpo": ai_cpo, "ai_cost_per_call": cost / 1000,
        "humans_equiv": N / A["human_dials_per_day"], "peak_share": peak_share,
        "concurrent": concurrent, "llm_rps": llm_rps, "day_minutes": day_minutes, "day_cost": day_cost,
        "day_orders": day_orders, "day_gmv": day_orders * aov_ai,
    }


def inr(x):
    return f"₹{x:,.1f}".replace(".0", "") if abs(x) < 10 else f"₹{x:,.0f}"


def markdown():
    d, m = model()
    out = []
    out.append("### Inputs taken from the synthetic data\n")
    out.append("| Input | Value |\n|---|---|")
    out.append(f"| Average typical order value (Retailer_Preferences) | {inr(d['typical_order_value'])} |")
    out.append(f"| Retailers with a valid cross-sell opportunity now | {d['retailers_with_cross_sell']} / 100 |")
    out.append(f"| Average value of the one cross-sell suggestion | {inr(d['avg_cross_sell_value'])} |")
    out.append(f"| Retailers due for a call today (rules engine) | {d['due_today']} (excl. {d['dnc']} DNC) |")
    ws = ", ".join(f"{k}: {v:.0%}" for k, v in sorted(d["window_share"].items()))
    out.append(f"| Preferred calling windows | {ws} |\n")
    out.append("### Unit economics (base case)\n")
    out.append("| Metric | Human telecaller | AI agent | Why it moves |\n|---|---|---|---|")
    out.append(f"| Calls per day | {A['human_dials_per_day']} per caller | elastic (thousands in parallel) | concurrency |")
    out.append(f"| Connect rate | {A['human_connect_rate']:.0%} | {A['ai_connect_rate']:.0%} | dials inside each retailer's preferred window, auto-retries |")
    out.append(f"| Order conversion (of connects) | {A['human_conversion']:.0%} | {A['ai_conversion']:.0%} | kept conservative: assumes AI converts slightly worse |")
    out.append(f"| Average order value | {inr(m['aov_h'])} | {inr(m['aov_ai'])} | +{inr(m['xs_uplift'])} from one accepted cross-sell in {A['ai_cross_sell_accept']:.0%} of orders; suggested qty from cycle demand |")
    out.append(f"| Cost per order | {inr(m['h_cpo'])} | {inr(m['ai_cpo'])} | ~{inr(m['ai_cost_per_call'])} per dial at {inr(A['ai_cost_per_min_inr'])}/min blended |")
    out.append(f"| Assortment | habit-driven | +1 targeted SKU offer per call | cross-sell rules + trade-up logic |")
    out.append("")
    out.append("### What 5 lakh calls a day implies\n")
    out.append("| Quantity | Estimate |\n|---|---|")
    out.append(f"| Human telecallers needed for the same volume | ~{m['humans_equiv']:,.0f} |")
    out.append(f"| Busiest window share ({max(d['window_share'], key=d['window_share'].get)}) | {m['peak_share']:.0%} of calls |")
    out.append(f"| Peak concurrent calls (incl. {A['retry_overhead']}x retry overhead) | ~{m['concurrent']:,.0f} |")
    out.append(f"| Peak LLM requests/sec (with {A['rule_fastpath_share']:.0%} of turns on the rule fast path) | ~{m['llm_rps']:,.0f} |")
    out.append(f"| Voice minutes per day | ~{m['day_minutes'] / 1e5:,.1f} lakh |")
    out.append(f"| Variable cost per day | ~{inr(m['day_cost'] / 1e5)} lakh |")
    out.append(f"| Orders per day | ~{m['day_orders'] / 1e5:,.2f} lakh |")
    out.append(f"| Average order value uplift vs today | +{(m['aov_ai'] / m['aov_h'] - 1):.1%} (cross-sell only; quantity nudges not counted) |")
    out.append(f"| Cost per order at scale | ~{inr(m['day_cost'] / m['day_orders'])} vs {inr(m['h_cpo'])} with people |")
    out.append("\n_All non-data rows are assumptions in `scripts/impact_model.py`; change them and re-run._")
    return "\n".join(out)


if __name__ == "__main__":
    print(markdown())
