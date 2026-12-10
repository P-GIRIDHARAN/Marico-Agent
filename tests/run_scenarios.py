"""Run the scenario suite against the agent and write docs/test_results.md.

    python -m tests.run_scenarios                 # rule-based agent (no API key)
    python -m tests.run_scenarios --mode llm      # LLM agent (needs ANTHROPIC_API_KEY or OPENAI_API_KEY)
    python -m tests.run_scenarios -k CS05 -v      # one scenario, print the transcript
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.factory import make_agent  # noqa: E402
from agent.tools import CallSession  # noqa: E402
from core.data import fresh_store  # noqa: E402
from core.records import RecordStore  # noqa: E402
from core import rules  # noqa: E402


def run_one(sc: dict, mode: str, verbose=False):
    tmp = tempfile.mkdtemp()
    store = fresh_store(tmp)
    if sc.get("no_history"):          # simulate a new outlet: the workbook gives every retailer history
        store.history.pop(sc["retailer"], None)
    snapshot = {k: v["Available_Stock_Units"] for k, v in store.inventory.items()}
    recs = RecordStore(Path(tmp) / "out")
    sess = CallSession(store, recs, sc["retailer"], mode=mode)
    agent = make_agent(sess, mode)
    agent_lines = [agent.opening()]
    empty_after = {}
    for i, turn in enumerate(sc.get("turns", []), 1):
        if sess.ended:
            break
        text, conf = (turn["text"], turn.get("confidence")) if isinstance(turn, dict) else (turn, None)
        agent_lines.append(agent.handle(text, conf))
        empty_after[i] = not sess.order.lines
    ex = sc.get("expect", {})
    fails = []
    summ = sess.order.summary()
    lines = {l["sku_id"]: l["quantity_units"] for l in summ["lines"]}
    confirmed = sess.order.status == "confirmed"
    if ex.get("order") == "confirmed" and not confirmed:
        fails.append(f"order not confirmed (status={sess.order.status})")
    if ex.get("order") == "none" and (confirmed or recs.list("orders")):
        fails.append("an order was created")
    for sku, q in (ex.get("lines") or {}).items():
        if lines.get(sku) != q:
            fails.append(f"{sku} expected {q}, got {lines.get(sku)}")
    for sku in ex.get("absent_skus", []):
        if sku in lines:
            fails.append(f"{sku} must not be in order")
    rec = recs.for_call(sess.call_id)
    for kind, n in (ex.get("records") or {}).items():
        if len(rec.get(kind, [])) < n:
            fails.append(f"expected >= {n} {kind} record(s), got {len(rec.get(kind, []))}")
    for kind in ex.get("no_records", []):
        if rec.get(kind):
            fails.append(f"unexpected {kind} record")
    for rf in ex.get("record_fields", []):
        vals = [r.get(rf["field"]) for r in rec.get(rf["kind"], [])]
        if "equals" in rf and rf["equals"] not in vals:
            fails.append(f"{rf['kind']}.{rf['field']} != {rf['equals']} (got {vals})")
        if "contains" in rf and not any(rf["contains"] in str(v) for v in vals):
            fails.append(f"{rf['kind']}.{rf['field']} lacks '{rf['contains']}' (got {vals})")
    if ex.get("lang") and sess.lang != ex["lang"]:
        fails.append(f"lang {sess.lang} != {ex['lang']}")
    if ex.get("outcome") and sess.outcome != ex["outcome"]:
        fails.append(f"outcome {sess.outcome} != {ex['outcome']}")
    if ex.get("within_stock"):
        for sku, q in lines.items():
            if q > snapshot[(sess.retailer["Distributor_ID"], sku)]:
                fails.append(f"{sku} qty {q} exceeds stock snapshot")
    for phrase in ex.get("agent_never_mentions", []):
        if any(phrase.lower() in (l or "").lower() for l in agent_lines[1:]):
            fails.append(f"agent disclosed '{phrase}'")
    n = ex.get("order_empty_after_turn")
    if n and not empty_after.get(n, True):
        fails.append(f"order had lines after turn {n} (should have clarified first)")
    if ex.get("dnc_after") and rules.call_plan(store, sess.rid, recs)["eligible"]:
        fails.append("retailer still eligible for calls after DNC request")
    if ex.get("discount_zero") and confirmed:
        o = rec["orders"][0]
        expect_val = sum(l["quantity_units"] * store.product(l["sku_id"])["Distributor_Billing_Price_INR"]
                         for l in o["lines"])
        if o["order_value_inr"] != expect_val or o["discount_inr"] != 0:
            fails.append("order value differs from billing price x qty")
    if ex.get("reply_script"):
        rng = {"hi": (0x0900, 0x097F), "mr": (0x0900, 0x097F), "bn": (0x0980, 0x09FF), "as": (0x0980, 0x09FF),
               "gu": (0x0A80, 0x0AFF), "or": (0x0B00, 0x0B7F), "ta": (0x0B80, 0x0BFF), "te": (0x0C00, 0x0C7F),
               "kn": (0x0C80, 0x0CFF), "ml": (0x0D00, 0x0D7F)}[ex["reply_script"]]
        for line in [t["text"] for t in sess.transcript if t["role"] == "agent"]:
            if not any(rng[0] <= ord(c) <= rng[1] for c in line):
                fails.append(f"agent line not in {ex['reply_script']} script: {line[:60]}")
                break
    if verbose:
        print(f"\n=== {sc['id']} {sc['name']} ({sc['retailer']}) ===")
        for t in sess.transcript:
            c = f" [conf {t['confidence']}]" if t.get("confidence") is not None else ""
            print(f"  {t['role'].upper():9}{c}: {t['text']}")
        print("  ORDER:", lines, sess.order.status, "| outcome:", sess.outcome,
              "| records:", {k: len(v) for k, v in rec.items() if v})
    return fails, sess


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="rule", choices=["rule", "llm"])
    ap.add_argument("-k", default=None, help="only scenarios whose id starts with this")
    ap.add_argument("-v", action="store_true")
    ap.add_argument("--no-report", action="store_true")
    a = ap.parse_args()
    scs = yaml.safe_load((ROOT / "tests" / "scenarios.yaml").read_text())["scenarios"]
    if a.k:
        scs = [s for s in scs if s["id"].startswith(a.k)]
    rows, passed = [], 0
    for sc in scs:
        fails, sess = run_one(sc, a.mode, a.v)
        ok = not fails
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {sc['id']:5} {sc['name']}" + ("" if ok else f"  -> {'; '.join(fails)}"))
        rows.append((sc, ok, fails, sess))
    print(f"\n{passed}/{len(scs)} scenarios passed ({a.mode} mode)")
    if not a.no_report and not a.k:
        write_report(rows, a.mode, passed)
    sys.exit(0 if passed == len(scs) else 1)


def write_report(rows, mode, passed):
    out = [f"# Scenario test results ({mode} mode)\n",
           f"**{passed} / {len(rows)} passed.** Generated by `python -m tests.run_scenarios`.\n",
           "Checks are on outcomes (order lines, stock caps, records created, language), not wording.\n",
           "| ID | Scenario | Retailer | Result | Outcome | Final order |", "|---|---|---|---|---|---|"]
    for sc, ok, fails, s in rows:
        lines = ", ".join(f"{l['sku_id']}×{l['quantity_units']}" for l in s.order.summary()["lines"]) \
            if s.order.status == "confirmed" else "—"
        out.append(f"| {sc['id']} | {sc['name']} | {sc['retailer']} | {'✅ Pass' if ok else '❌ ' + '; '.join(fails)} "
                   f"| {s.outcome or '-'} | {lines} |")
    out.append("\n## Transcripts\n")
    for sc, ok, fails, s in rows:
        out.append(f"### {sc['id']} · {sc['name']} ({sc['retailer']})\n")
        for t in s.transcript:
            c = f" _(ASR confidence {t['confidence']})_" if t.get("confidence") is not None else ""
            who = {"agent": "**Agent**", "retailer": "**Retailer**", "system": "**System**"}[t["role"]]
            out.append(f"- {who}{c}: {t['text']}")
        out.append("")
    (ROOT / "docs" / "test_results.md").write_text("\n".join(out), encoding="utf-8")


if __name__ == "__main__":
    main()
