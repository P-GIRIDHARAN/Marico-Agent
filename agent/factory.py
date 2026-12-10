"""Pick the agent implementation. 'llm' needs an API key; otherwise the rule agent is used."""
import os
from pathlib import Path

from .rule_agent import RuleAgent
from .tools import CallSession

KEY_VARS = ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY")


def load_dotenv(path: Path = Path(__file__).resolve().parent.parent / ".env"):
    """Minimal .env loader (KEY=value lines) so Windows users don't have to set env vars by hand."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.split(" #")[0].strip().strip('"').strip("'")
        if k and v and not os.getenv(k):
            os.environ[k] = v


load_dotenv()


_key_check: dict = {}


def llm_key_problem() -> str | None:
    """Why the configured LLM key cannot be used, or None. Checked once per server start with a cheap
    'list models' request, so a revoked or mistyped key never puts live calls into LLM mode (each call
    would otherwise fail on its first turn and be escalated as agent_technical_issue).
    Network errors are not treated as a key problem: the key may be fine and the network back soon."""
    if "result" in _key_check:
        return _key_check["result"]
    import json
    import urllib.error
    import urllib.request
    from .llm_agent import LLMAgent
    p = LLMAgent.detect_provider()
    problem = None
    if p:
        key = os.getenv(LLMAgent.PROVIDERS[p][0], "")
        if p == "gemini":
            req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                                         headers={"x-goog-api-key": key})
        elif p == "anthropic":
            req = urllib.request.Request("https://api.anthropic.com/v1/models?limit=1",
                                         headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        else:
            base = (os.getenv("OPENAI_BASE_URL") if p == "openai" else LLMAgent.PROVIDERS[p][1]) \
                or "https://api.openai.com/v1"
            req = urllib.request.Request(base.rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"})
        try:
            urllib.request.urlopen(req, timeout=6).close()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                try:
                    msg = json.loads(e.read().decode("utf-8", "replace")).get("error", {}).get("message", "")
                except Exception:
                    msg = ""
                problem = f"{p} rejected the API key ({e.code}){': ' + msg[:160] if msg else ''}"
        except Exception:
            pass
    _key_check["result"] = problem
    return problem


def llm_available() -> bool:
    from .llm_agent import LLMAgent
    return LLMAgent.detect_provider() is not None and not llm_key_problem()


def llm_provider() -> str | None:
    from .llm_agent import LLMAgent
    p = LLMAgent.detect_provider()
    if not p:
        return None
    return f"{p} · {os.getenv('LLM_MODEL') or LLMAgent.PROVIDERS[p][2]}"


def default_mode() -> str:
    m = os.getenv("AGENT_MODE")
    if m in ("rule", "llm"):
        return m if (m == "rule" or llm_available()) else "rule"
    return "llm" if llm_available() else "rule"


def make_agent(session: CallSession, mode: str | None = None):
    mode = mode or default_mode()
    if mode == "llm":
        if not llm_available():
            problem = llm_key_problem() if any(os.getenv(k) for k in KEY_VARS) else None
            raise RuntimeError(f"LLM mode is unavailable: {problem}. Put a working key in .env and restart."
                               if problem else
                               "LLM mode needs an API key in .env: ANTHROPIC_API_KEY (Claude), GROQ_API_KEY, "
                               "OPENAI_API_KEY, or GEMINI_API_KEY with LLM_PROVIDER=gemini")
        from .llm_agent import LLMAgent
        session.mode = "llm"
        return LLMAgent(session)
    session.mode = "rule"
    return RuleAgent(session)
