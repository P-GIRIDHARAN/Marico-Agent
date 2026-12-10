"""Unit tests for the core engine and the LLM tool loop (fake client, no network).

    python -m pytest tests/test_core.py -q      (or: python tests/test_core.py)
"""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.llm_agent import LLMAgent  # noqa: E402
from agent.tools import CallSession  # noqa: E402
from core import nlu, rules  # noqa: E402
from core.data import fresh_store  # noqa: E402
from core.order import Order, OrderError  # noqa: E402
from core.records import RecordStore  # noqa: E402


def _env():
    d = tempfile.mkdtemp()
    return fresh_store(d), RecordStore(Path(d) / "out")


def test_quantity_and_units():
    P = _env()[0].products
    m = nlu.parse_items("Parachute 500 ml ke 15 aur 200 ml ke 10", P)
    assert [(x.sku, x.qty) for x in m] == [("P001", 15), ("P002", 10)]
    assert nlu.parse_items("ek darjan Nihar 200 ml", P)[0].qty == 12
    assert nlu.parse_items("Parachute 1 litre ke 3 box", P)[0].unit_issue == "box"
    g = nlu.parse_items("Saffola Gold 10 litre", P)[0]
    assert g.unit_issue == "volume" and g.sku is None
    assert nlu.parse_items("Parachute chhota bottle", P)[0].sku is None  # ambiguous -> clarify
    assert nlu.parse_items("पैराशूट 500 ml के 12 पीस", P)[0].qty == 12


def test_order_rules():
    store, _ = _env()
    r = store.retailer("R003")  # D001
    o = Order(store, r, "T")
    try:
        o.set_qty("P012", 1)
        assert False
    except OrderError as e:
        assert e.code == "out_of_stock"
    try:
        o.set_qty("P007", 8)  # only 7 at D001
        assert False
    except OrderError as e:
        assert e.code == "exceeds_stock" and e.data["available"] == 7
    o.set_qty("P001", 5)
    try:
        o.confirm("haan")
        assert False
    except OrderError as e:
        assert e.code == "not_read_back"
    o.read_back()
    o.set_qty("P001", 6)          # change after read-back -> back to draft
    assert o.status == "draft"
    o.read_back()
    rec = o.confirm("haan")
    assert rec["order_value_inr"] == 6 * 176 and rec["discount_inr"] == 0
    assert store.stock("D001", "P001")["available"] == 134 - 6


def test_plan_and_dnc():
    store, recs = _env()
    assert not rules.call_plan(store, "R001")["eligible"]          # DNC in data
    plan = rules.call_plan(store, "R064")
    assert plan["eligible"] and plan["pitch"]
    assert all(x["available"] > 0 for x in plan["recommendations"])
    assert plan["cross_sell"]["sku"] in ("P006", "P007")


class FakeAnthropic:
    """Replays a scripted sequence of model responses (tool calls then text)."""

    def __init__(self, script):
        self.script = list(script)
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        blocks = self.script.pop(0)
        return SimpleNamespace(content=blocks)


def tu(i, name, args):
    return {"type": "tool_use", "id": f"t{i}", "name": name, "input": args}


def tx(t):
    return {"type": "text", "text": t}


def test_llm_tool_loop_enforces_rules():
    store, recs = _env()
    s = CallSession(store, recs, "R003", mode="llm")
    script = [
        [tx("Namaste! Main Priya, Marico ki AI sales assistant. Kya Friends Provisions se baat ho rahi hai?")],
        [tu(1, "verify_identity", {"confirmed": True}), tu(2, "get_sales_brief", {})],
        [tx("Dhanyavaad! Kitne bhejoon?")],
        # model tries to add more than stock -> tool refuses
        [tu(3, "set_item_quantity", {"sku_id": "P007", "quantity": 10, "unit": "packs"})],
        [tu(4, "set_item_quantity", {"sku_id": "P001", "quantity": 2, "unit": "boxes"})],
        [tx("Abhi sirf 7 pack hain. Aur box mein kitne piece?")],
        # model tries to confirm without read-back -> refused, then reads back and confirms
        [tu(5, "set_item_quantity", {"sku_id": "P007", "quantity": 7, "unit": "packs"}),
         tu(6, "confirm_order", {"retailer_confirmation": "haan"})],
        [tu(7, "read_back_order", {})],
        [tx("Saffola Gold 5 litre ke 7 pack, total ₹5,740. Place kar doon?")],
        [tu(8, "confirm_order", {"retailer_confirmation": "haan kar do"}), tu(9, "end_call", {"outcome": "order_placed"})],
        [tx("Order place ho gaya. Dhanyavaad!")],
    ]
    a = LLMAgent(s, provider="anthropic", model="fake", client=FakeAnthropic(script))
    a.opening()
    a.handle("haan ji")
    a.handle("Saffola Gold 5 litre ke 10, Parachute 500 ml ke 2 box")
    a.handle("7 theek hai, box rehne do")
    a.handle("haan kar do")
    ev = {e["tool"]: e["result"] for e in s.events}
    results = [e for e in s.events if e["tool"] == "set_item_quantity"]
    assert results[0]["result"]["error"] == "exceeds_stock"
    assert results[1]["result"]["error"] == "unit_unclear"
    confirms = [e for e in s.events if e["tool"] == "confirm_order"]
    assert confirms[0]["result"]["error"] == "not_read_back"
    assert confirms[1]["result"]["ok"]
    assert s.order.status == "confirmed" and s.order.lines == {"P007": 7}
    assert s.ended and s.outcome == "order_placed"
    assert ev["get_sales_brief"]


def test_llm_brief_gated_by_identity():
    store, recs = _env()
    s = CallSession(store, recs, "R003", mode="llm")
    a = LLMAgent(s, provider="anthropic", model="fake", client=FakeAnthropic([]))
    assert a._run_tool("get_sales_brief", {})["error"] == "identity_not_verified"


def test_every_line_in_every_language():
    from agent import phrases
    assert phrases.missing_keys() == {}


def test_indic_understanding():
    P = _env()[0].products
    cases = {
        "ta": ("பாராசூட் 500 ml பத்து பீஸ் அனுப்புங்க", "P001", 10),
        "te": ("సఫోలా గోల్డ్ 5 లీటర్ రెండు పంపండి", "P007", 2),
        "kn": ("ಪ್ಯಾರಾಚೂಟ್ 500 ml ಹತ್ತು ಪೀಸ್ ಕಳುಹಿಸಿ", "P001", 10),
        "ml": ("പാരച്യൂട്ട് 500 ml പത്ത് പീസ് അയക്കൂ", "P001", 10),
        "mr": ("पॅराशूट 500 ml दहा पीस पाठवा", "P001", 10),
        "gu": ("પેરાશૂટ 500 ml દસ પીસ મોકલો", "P001", 10),
        "bn": ("প্যারাসুট 500 ml দশটা পিস পাঠান", "P001", 10),
        "or": ("ପାରାସୁଟ 500 ml ଦଶ ପିସ ପଠାନ୍ତୁ", "P001", 10),
        "as": ("পেৰাচুট 500 ml দহটা পিচ পঠিয়াই দিয়ক", "P001", 10),
    }
    for lang, (text, sku, qty) in cases.items():
        nlu.set_lang(lang)
        m = nlu.parse_items(text, P)
        assert m and m[0].sku == sku and m[0].qty == qty, (lang, text, m)
    nlu.set_lang("ta")
    assert nlu.has_intent("திரும்ப கால் பண்ணாதீங்க", "dnc")
    assert nlu.has_intent("இப்போ பிஸியா இருக்கேன், சாயங்காலம் 5 மணிக்கு கூப்பிடுங்க", "busy")
    nlu.set_lang("hi")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
