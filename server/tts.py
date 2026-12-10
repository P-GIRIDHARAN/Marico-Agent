"""Natural-sounding speech, with server-side engines tried in order so every language always has a voice:
  0. Gemini TTS (gemini-3.8-flash-tts), when GEMINI_API_KEY is set: the most natural, and it speaks all
     11 languages including the English words mixed into them. The key is used for voice only.
  1. Microsoft neural voices via the free `edge-tts` package (no API key)
  2. Google voices via `gTTS` (Hindi, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Bengali,
     English; Odia is read by the Hindi voice and Assamese by the Bengali voice after script conversion)
If both fail, the browser's own voice is used.

One warm female voice per language, matching the "Priya" persona. Text is prepared for speech
(₹ amounts read as "176 rupees" in the right language, etc.). If a voice is not offered for a language
(Odia/Assamese can be missing on some accounts), the text is converted to a close script and spoken
by the nearest voice. If edge-tts is not installed or offline, the browser's own voice is used instead.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections import OrderedDict

from agent.phrases import GR
from core import indic, translit

VOICES = {
    "hi": ["hi-IN-SwaraNeural"], "en": ["en-IN-NeerjaExpressiveNeural", "en-IN-NeerjaNeural"],
    "ta": ["ta-IN-PallaviNeural"], "te": ["te-IN-ShrutiNeural"], "kn": ["kn-IN-SapnaNeural"],
    "ml": ["ml-IN-SobhanaNeural"], "mr": ["mr-IN-AarohiNeural"], "gu": ["gu-IN-DhwaniNeural"],
    "bn": ["bn-IN-TanishaaNeural"], "or": ["or-IN-SubhasiniNeural"], "as": ["as-IN-YashicaNeural"],
}
# Fallbacks: (convert function, voice)
FALLBACK = {
    "or": (lambda t: indic.to_devanagari(t), "hi-IN-SwaraNeural"),
    "as": (lambda t: t.replace("ৰ", "র").replace("ৱ", "ব"), "bn-IN-TanishaaNeural"),
}
RATE = {"en": "+3%", "hi": "+3%"}

_cache: OrderedDict = OrderedDict()
_bad_voices: set[str] = set()


GTTS_LANG = {"hi": "hi", "en": "en", "ta": "ta", "te": "te", "kn": "kn", "ml": "ml", "mr": "mr", "gu": "gu",
             "bn": "bn", "or": "hi", "as": "bn"}
_status: dict = {}


def _has(mod):
    try:
        __import__(mod)
        return True
    except ImportError:
        return False


def available() -> bool:
    return gemini_enabled() or _has("edge_tts") or _has("gtts")


# ---------------------------------------------------------------- Gemini TTS (voice only)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
LANG_NAME = {"hi": "Hindi", "en": "Indian English", "ta": "Tamil", "te": "Telugu", "kn": "Kannada",
             "ml": "Malayalam", "mr": "Marathi", "gu": "Gujarati", "bn": "Bengali", "or": "Odia", "as": "Assamese"}
GEMINI_STYLE = ("a warm, friendly young Indian woman on a sales call to a shopkeeper, speaking natural "
                "conversational {lang} at a brisk pace; English words and brand names in an Indian accent")


def gemini_enabled() -> bool:
    return bool(os.getenv("GEMINI_API_KEY")) and os.getenv("TTS_ENGINE", "").lower() not in ("edge", "free", "off")


def _find_audio(node):
    """Last base64 audio payload anywhere in the response (steps[].content[] with type audio)."""
    found = None
    if isinstance(node, dict):
        if isinstance(node.get("data"), str) and (node.get("type") == "audio"
                                                   or str(node.get("mime_type", "")).startswith("audio")):
            found = node["data"]
        for v in node.values():
            found = _find_audio(v) or found
    elif isinstance(node, list):
        for v in node:
            found = _find_audio(v) or found
    return found


def _gemini_sync(text: str, lang: str) -> bytes:
    body = {
        "model": os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts"),
        "input": [{"type": "user_input", "content": [{
            "type": "text", "text": text,
            "annotations": [{"type": "speech_metadata",
                             "style": GEMINI_STYLE.format(lang=LANG_NAME.get(lang, "Indian English"))}]}]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": os.getenv("GEMINI_TTS_VOICE", "Sulafat")}]},
    }
    req = urllib.request.Request(GEMINI_URL, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "x-goog-api-key": os.getenv("GEMINI_API_KEY", "")})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = _find_audio(json.loads(r.read().decode("utf-8")))
    if not data:
        raise RuntimeError("Gemini returned no audio")
    return base64.b64decode(data)   # WAV (RIFF), 24 kHz mono 16-bit


_gemini_slots: asyncio.Semaphore | None = None


async def _gemini(text: str, lang: str) -> bytes:
    """One sentence through Gemini TTS. At most 2 requests at a time (the page asks for every sentence at
    once, which trips the free tier's per-minute limit), and one retry after a short wait on 429/5xx."""
    global _gemini_slots
    if _gemini_slots is None:
        _gemini_slots = asyncio.Semaphore(int(os.getenv("GEMINI_TTS_PARALLEL", "2")))
    async with _gemini_slots:
        try:
            return await asyncio.wait_for(asyncio.to_thread(_gemini_sync, text, lang), timeout=22)
        except urllib.error.HTTPError as e:
            if not (e.code == 429 or e.code >= 500):
                return await _gemini_once(text, lang, err=e)
        await asyncio.sleep(1.5)
        return await _gemini_once(text, lang)


async def _gemini_once(text: str, lang: str, err: urllib.error.HTTPError | None = None) -> bytes:
    try:
        if err is not None:
            raise err
        return await asyncio.wait_for(asyncio.to_thread(_gemini_sync, text, lang), timeout=22)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8", "replace")).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        why = f"Gemini voice HTTP {e.code}{': ' + msg[:160] if msg else ''}"
        if e.code in (400, 401, 403, 404):      # bad / suspended key or model: off until restart
            _status["gemini_off"] = why
        elif "per day" in msg.lower():           # free tier: 10 voice requests a day -> off for an hour
            _status["gemini_down_until"] = time.time() + 3600
        else:                                    # 429 per-minute limit, 5xx: use the free voices for 20 s
            _status["gemini_down_until"] = time.time() + 20
        _status["gemini_error"] = why
        raise RuntimeError(why) from None
    except Exception as e:
        _status["gemini_down_until"] = time.time() + 20
        _status["gemini_error"] = f"Gemini voice: {str(e)[:160] or 'timeout'}"
        raise


def gemini_usable() -> bool:
    return gemini_enabled() and not _status.get("gemini_off") and not _status.get("gemini_down_until", 0) > time.time()


def mime_of(audio: bytes) -> str:
    return "audio/wav" if audio[:4] == b"RIFF" else "audio/mpeg"


def prepare(text: str, lang: str) -> str:
    """Make text speakable: rupee amounts, brackets, symbols."""
    rupee = GR.get(lang, GR["en"])["rupee"]
    t = re.sub(r"\[.*?\]", "", text)
    t = re.sub(r"₹\s?([\d,]+)", lambda m: f"{m.group(1).replace(',', '')} {rupee}", t)
    t = t.replace("×", " x ").replace("•", " ")
    t = re.sub(r"\bml\b", "ML", t)
    return re.sub(r"\s{2,}", " ", t).strip()


async def _synth(text: str, voice: str, rate: str) -> bytes:
    import edge_tts

    async def run():
        comm = edge_tts.Communicate(text, voice, rate=rate)
        audio = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
        return bytes(audio)
    audio = await asyncio.wait_for(run(), timeout=10)
    if not audio:
        raise RuntimeError("no audio returned")
    return audio


def _gtts_sync(text: str, lang: str) -> bytes:
    from gtts import gTTS
    t = text
    if lang == "or":
        t = indic.to_devanagari(text)
    elif lang == "as":
        t = text.replace("\u09f0", "\u09b0").replace("\u09f1", "\u09ac")
    buf = io.BytesIO()
    gTTS(t, lang=GTTS_LANG.get(lang, "en"), tld="co.in").write_to_fp(buf)
    return buf.getvalue()


async def _gtts(text: str, lang: str) -> bytes:
    return await asyncio.wait_for(asyncio.to_thread(_gtts_sync, text, lang), timeout=12)


async def synthesize(text: str, lang: str) -> tuple[bytes, str]:
    """Return (mp3 bytes, voice used). Tries neural voices, then Google voices. Raises if all fail."""
    lang = lang if lang in VOICES else "en"
    spoken = prepare(text, lang)
    key = (spoken, lang)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    errors = []
    if gemini_usable():
        try:
            audio = await _gemini(spoken, lang)
            return _remember(key, audio, "gemini-" + os.getenv("GEMINI_TTS_VOICE", "Sulafat"))
        except Exception as e:
            errors.append(str(e)[:200])
    # Gemini reads English words inside Indian-language text; the voices below skip them, so spell
    # brands, store names and trade words in the call's own script ("Marico" -> "மாரிகோ")
    spoken = translit.to_native(spoken, lang)
    if _has("edge_tts") and not _status.get("edge_down_until", 0) > time.time():
        attempts = [(spoken, v) for v in VOICES[lang] if v not in _bad_voices]
        if lang in FALLBACK:
            conv, v = FALLBACK[lang]
            attempts.append((conv(spoken), v))
        for txt, voice in attempts:
            try:
                audio = await _synth(txt, voice, RATE.get(lang, "+0%"))
                return _remember(key, audio, voice)
            except Exception as e:  # voice missing / network
                msg = str(e).lower()
                errors.append(f"neural {voice}: {str(e)[:120]}")
                if any(w in msg for w in ("connect", "timeout", "ssl", "resolve", "network")) or isinstance(e, asyncio.TimeoutError):
                    _status["edge_down_until"] = time.time() + 120   # don't wait on it for every sentence
                    _status["edge_error"] = str(e)[:200] or "timeout"
                    break
                _bad_voices.add(voice)   # voice not offered -> skip it next time
    if _has("gtts"):
        try:
            audio = await _gtts(spoken, lang)
            return _remember(key, audio, f"google-{GTTS_LANG.get(lang, 'en')}")
        except Exception as e:
            errors.append(f"google: {str(e)[:120] or 'timeout'}")
            _status["gtts_error"] = str(e)[:200] or "timeout"
    raise RuntimeError("; ".join(errors) or "no TTS engine installed (pip install edge-tts gTTS)")


def _remember(key, audio, voice):
    _cache[key] = (audio, voice)
    if len(_cache) > 400:
        _cache.popitem(last=False)
    return audio, voice


async def check() -> dict:
    """Quick health check used by the console's voice-check panel."""
    out = {}
    if not gemini_enabled():
        out["gemini"] = {"ok": False, "why": "not used (put GEMINI_API_KEY in .env to use Gemini's voice)"}
    else:
        _status.pop("gemini_off", None); _status.pop("gemini_down_until", None)
        try:
            await _gemini("नमस्ते", "hi")
            out["gemini"] = {"ok": True, "why": "Gemini voice working (" + os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts") + ")"}
        except Exception as e:
            out["gemini"] = {"ok": False, "why": str(e)[:200]}
    if not _has("edge_tts"):
        out["neural"] = {"ok": False, "why": "edge-tts not installed (pip install edge-tts)"}
    else:
        try:
            await _synth("नमस्ते", "hi-IN-SwaraNeural", "+0%")
            out["neural"] = {"ok": True, "why": "Microsoft neural voices reachable"}
            _status.pop("edge_down_until", None)
        except Exception as e:
            out["neural"] = {"ok": False, "why": f"cannot reach Microsoft voice service: {str(e)[:140] or 'timeout'}"}
    if not _has("gtts"):
        out["google"] = {"ok": False, "why": "gTTS not installed (pip install gTTS)"}
    else:
        try:
            await _gtts("வணக்கம்", "ta")
            out["google"] = {"ok": True, "why": "Google voices reachable"}
        except Exception as e:
            out["google"] = {"ok": False, "why": f"cannot reach Google voices: {str(e)[:140] or 'timeout'}"}
    return out
