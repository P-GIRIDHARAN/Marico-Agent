"""Server-side speech recognition: works in ANY browser (Edge, Chrome, Brave, Firefox).

The page records your voice (16 kHz WAV, cut at the end of each sentence by a simple voice-activity
detector) and posts it here. We transcribe it with Google's free web speech service through the
`SpeechRecognition` package (no key needed, internet required), in the call's language.

Odia/Assamese: if the service returns nothing for or-IN / as-IN, we retry with Hindi / Bengali and
convert the transcript back into Odia / Assamese script, so the offline engine's lexicons still apply.
"""
from __future__ import annotations

import io
import wave

from core import indic

FALLBACK_LANG = {"or-IN": "hi-IN", "as-IN": "bn-IN"}


def available() -> tuple[bool, str]:
    try:
        import speech_recognition  # noqa: F401
        return True, "ok"
    except ImportError:
        return False, "SpeechRecognition not installed: run  pip install SpeechRecognition"


def _audio_from_wav(data: bytes):
    import speech_recognition as sr
    with wave.open(io.BytesIO(data), "rb") as w:
        rate, width, ch = w.getframerate(), w.getsampwidth(), w.getnchannels()
        frames = w.readframes(w.getnframes())
    if ch != 1:
        raise ValueError("expected mono audio")
    return sr.AudioData(frames, rate, width), len(frames) / (rate * width)


def _google(audio, lang: str) -> tuple[str, float | None]:
    import speech_recognition as sr
    r = sr.Recognizer()
    try:
        res = r.recognize_google(audio, language=lang, show_all=True)
    except sr.UnknownValueError:
        return "", None
    if not res or not isinstance(res, dict) or not res.get("alternative"):
        return "", None
    alt = res["alternative"][0]
    return alt.get("transcript", "").strip(), alt.get("confidence")


def transcribe(wav_bytes: bytes, lang: str) -> dict:
    """Return {"text", "confidence", "lang_used", "seconds"}. Raises RuntimeError on service errors."""
    import speech_recognition as sr
    audio, secs = _audio_from_wav(wav_bytes)
    try:
        text, conf = _google(audio, lang)
        used = lang
        if not text and lang in FALLBACK_LANG:
            used = FALLBACK_LANG[lang]
            text, conf = _google(audio, used)
            if text and lang == "or-IN":
                text = indic.from_devanagari(text, "or")
    except sr.RequestError as e:
        raise RuntimeError(f"speech service unreachable: {e}") from e
    return {"text": text, "confidence": conf, "lang_used": used, "seconds": round(secs, 2)}
