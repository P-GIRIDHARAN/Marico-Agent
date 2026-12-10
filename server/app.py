"""FastAPI server: call API for the voice console + mock distributor OMS endpoints.

    uvicorn server.app:app --reload --port 8000     then open http://localhost:8000
"""
from __future__ import annotations

import threading
from collections import Counter
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from agent.factory import default_mode, llm_available, llm_key_problem, llm_provider, make_agent
from agent.tools import CallSession
from core import rules
from core.data import DEFAULT_DB, DataStore, build_db
from core import indic
from core.records import KINDS, RecordStore
from server import stt, tts

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="Marico AI Telecalling Agent", version="1.0")
_lock = threading.Lock()
state = {"store": DataStore(DEFAULT_DB), "records": RecordStore(ROOT / "outputs"), "calls": {}}


class StartCall(BaseModel):
    retailer_id: str
    mode: str | None = None


class Utterance(BaseModel):
    text: str
    confidence: float | None = None


def _call(cid):
    c = state["calls"].get(cid)
    if not c:
        raise HTTPException(404, "Unknown call")
    return c


@app.get("/")
def index():
    return FileResponse(ROOT / "ui" / "index.html")


@app.get("/api/meta")
def meta():
    return {"default_mode": default_mode(), "llm_available": llm_available(), "llm_provider": llm_provider(),
            "llm_problem": llm_key_problem() if llm_provider() else None,
            "neural_tts": tts.available(), "gemini_tts": tts.gemini_enabled(), "server_stt": stt.available()[0], "locales": indic.LOCALES}


@app.get("/api/voice-check")
async def voice_check():
    """What works on this machine: neural voice, Google voice, server speech recognition."""
    out = await tts.check()
    ok, why = stt.available()
    out["server_stt"] = {"ok": ok, "why": "installed; needs internet to Google speech" if ok else why}
    return out


@app.post("/api/stt")
async def transcribe(request: Request, lang: str = "hi-IN"):
    """Transcribe one utterance (16 kHz mono WAV) recorded by the console."""
    ok, why = stt.available()
    if not ok:
        return JSONResponse({"error": why}, status_code=503)
    data = await request.body()
    if len(data) < 2000:
        return {"text": "", "confidence": None}
    try:
        return await run_in_threadpool(stt.transcribe, data, lang)
    except Exception as e:
        return JSONResponse({"error": str(e)[:240]}, status_code=503)


@app.get("/api/tts")
async def speak(text: str, lang: str = "en"):
    """Neural voice for one sentence (mp3). 503 -> the browser falls back to its own voice."""
    if not tts.available():
        return JSONResponse({"error": "edge-tts not installed"}, status_code=503)
    try:
        audio, voice = await tts.synthesize(text[:600], lang)
    except Exception as e:
        return JSONResponse({"error": str(e)[:200]}, status_code=503)
    return Response(audio, media_type=tts.mime_of(audio), headers={"X-Voice": voice, "Cache-Control": "max-age=3600"})


@app.get("/api/retailers")
def retailers():
    s, r = state["store"], state["records"]
    out = []
    for rid, ret in s.retailers.items():
        p = s.prefs(rid)
        out.append({"retailer_id": rid, "name": ret["Retailer_Name"], "city": ret["City"],
                    "language": p.get("Preferred_Language"), "distributor_id": ret["Distributor_ID"],
                    "dnc": p.get("Do_Not_Call_Flag") == "Yes" or r.is_dnc(rid)})
    return out


@app.get("/api/plan/{rid}")
def plan(rid: str):
    if not state["store"].retailer(rid):
        raise HTTPException(404, "Unknown retailer")
    return rules.call_plan(state["store"], rid, state["records"])


@app.get("/api/stock/{rid}")
def stock(rid: str):
    """Every SKU at the retailer's mapped distributor, with this retailer's last order (for the console)."""
    s = state["store"]
    ret = s.retailer(rid)
    if not ret:
        raise HTTPException(404, "Unknown retailer")
    did = ret["Distributor_ID"]
    out = []
    for sku, p in s.products.items():
        st, h = s.stock(did, sku), s.history_for(rid, sku)
        out.append({"sku": sku, "name": f"{p['Product_Name']} {p['Pack_Size']}", "brand": p["Brand"],
                    "pack": p["Pack_Size"], "price": p["Distributor_Billing_Price_INR"], "mrp": p["MRP_INR"],
                    "available": st["available"], "status": st["status"],
                    "last_qty": h["Last_Order_Quantity_Units"] if h else None})
    return {"distributor_id": did, "items": out}


@app.get("/api/call-list")
def call_list(limit: int = 40):
    return rules.call_list(state["store"], state["records"], limit)


@app.post("/api/calls")
def start_call(body: StartCall):
    with _lock:
        try:
            sess = CallSession(state["store"], state["records"], body.retailer_id)
            agent = make_agent(sess, body.mode)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(400, str(e))
        text = agent.opening()
        state["calls"][sess.call_id] = (sess, agent)
        return {"call_id": sess.call_id, "agent_text": text, "state": sess.state(), "plan": sess.plan}


@app.post("/api/calls/{cid}/say")
def say(cid: str, body: Utterance):
    sess, agent = _call(cid)
    with _lock:
        text = agent.handle(body.text, body.confidence)
    return {"agent_text": text, "state": sess.state()}


@app.get("/api/calls/{cid}")
def get_call(cid: str):
    return _call(cid)[0].state()


@app.post("/api/calls/{cid}/hangup")
def hangup(cid: str):
    sess, _ = _call(cid)
    sess.close("retailer_hung_up")
    return sess.state()


@app.get("/api/records")
def records():
    return {k: state["records"].list(k)[-50:] for k in KINDS}


@app.get("/api/oms/orders")
def oms_orders():
    """Mock distributor OMS feed: confirmed orders in the integration format."""
    return state["records"].list("orders")


@app.get("/api/stats")
def stats():
    calls = state["records"].list("calls")
    orders = state["records"].list("orders")
    oc = Counter(c["outcome"] for c in calls)
    connected = sum(v for k, v in oc.items() if k not in ("blocked_do_not_call", "wrong_party"))
    value = sum(o["order_value_inr"] for o in orders)
    lines = sum(len(o["lines"]) for o in orders)
    return {"calls": len(calls), "connected": connected, "orders": len(orders),
            "conversion": round(len(orders) / connected, 2) if connected else 0,
            "order_value_inr": value, "aov_inr": round(value / len(orders)) if orders else 0,
            "lines_per_order": round(lines / len(orders), 1) if orders else 0, "outcomes": dict(oc)}


@app.post("/api/reset")
def reset():
    """Demo reset: rebuild stock from the workbook and clear all outputs."""
    with _lock:
        state["store"].con.close()
        build_db(db_path=DEFAULT_DB)
        state["store"] = DataStore(DEFAULT_DB)
        state["records"].clear()
        state["calls"].clear()
    return {"ok": True}
