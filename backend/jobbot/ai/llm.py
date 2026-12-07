"""One interface over free LLM providers: Gemini (default), Groq, or local Ollama.

Rate limiting: every model has a requests-per-minute and requests-per-day budget
(config/settings.json -> llm.limits). Calls wait for a free slot, daily counts are
stored in the database, and when Gemini's daily quota is used up the bot switches
to Groq if a GROQ_API_KEY is set, otherwise it stops cleanly for the day.
"""
import collections
import json
import os
import re
import threading
import time

import requests

from jobbot.core import config
from jobbot.core import db
from jobbot.core import limits
from jobbot.core import runtime

MAX_RETRIES = 5
CALL_TIMEOUT = 90  # seconds one AI answer may take before the next model is tried
DEFAULT_LIMITS = {"rpm": 8, "rpd": 200}
GROQ_MODELS = ("openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b")

_windows: dict[str, collections.deque] = collections.defaultdict(collections.deque)
_lock = threading.Lock()
_gemini_clients: dict = {}  # API key -> client; never replaced while another account's request uses one
_no_thinking_config: set[str] = set()
# A model that was overloaded (or did not answer in time) is tried last for a while, instead of first again on every
# request: scoring 160 jobs no longer waits on the same busy model 30 times over.
BUSY_COOLDOWN = 300  # seconds
_busy_until: dict[str, float] = {}


def _fresh_first(chain: list[str]) -> list[str]:
    """The chain with models that were busy in the last BUSY_COOLDOWN seconds moved to the end (still tried, last)."""
    now = time.time()
    return [m for m in chain if _busy_until.get(m, 0) <= now] + [m for m in chain if _busy_until.get(m, 0) > now]


class LLMError(Exception):
    pass


class QuotaExhausted(LLMError):
    pass


class LimitReached(QuotaExhausted):
    """The site owner's daily AI limit for this account (Admin page) is used up."""


class ModelMissing(LLMError):
    """This model does not exist for this key (renamed or retired by Google): the next model is tried."""


class KeyInvalid(LLMError):
    """Google says the saved Gemini key is not valid (deleted, revoked or mistyped): no model will work until a new one."""


KEY_BAD_FILE = "gemini_key_bad.json"  # in the account's config folder while its Gemini key is known to be bad
KEY_BAD_MESSAGE = ("Your Gemini API key stopped working (Google says it is not valid). Paste a new one on the Setup page; "
                   "a free key is at aistudio.google.com/apikey.")


def key_bad() -> bool:
    """True after Google refused this account's Gemini key, until a new key is saved or works again."""
    return (config.CONFIG_DIR / KEY_BAD_FILE).exists()


def set_key_bad(bad: bool):
    f = config.CONFIG_DIR / KEY_BAD_FILE
    try:
        if bad and not f.exists():
            f.write_text('{"since": "%s"}' % time.strftime("%Y-%m-%d %H:%M"), encoding="utf-8")
        elif not bad and f.exists():
            f.unlink()
    except OSError:
        pass


class Busy(QuotaExhausted):
    """Every model is overloaded right now (Google's "503 high demand"): nothing is lost, try again in a while."""


class _RateLimited(Exception):
    def __init__(self, msg: str, retry_after: float | None = None, daily: bool = False):
        super().__init__(msg)
        self.retry_after = retry_after
        self.daily = daily


def provider() -> str:
    return (config.secret("LLM_PROVIDER", "gemini") or "gemini").lower()


def _llm_settings() -> dict:
    try:
        return config.load_settings().get("llm", {})
    except config.ConfigError:
        return {}


def models_for(purpose: str, prov: str | None = None) -> list[str]:
    """Models to try in order. Each Gemini model has its own free daily quota, so when one is used up
    the next one in settings (llm.agent_models / llm.scoring_models) takes over."""
    prov = prov or provider()
    s = _llm_settings()
    if prov == "gemini":
        if purpose == "form":  # Easy Apply forms: the fast, high-quota models first, the stronger ones as backup
            fast, strong = models_for("scoring", prov), models_for("agent", prov)
            return fast + [m for m in strong if m not in fast]
        kind = "scoring" if purpose == "scoring" else "agent"
        chain = list(s.get(f"{kind}_models") or [])
        first = s.get(f"{kind}_model") or os.getenv("GEMINI_MODEL", "gemini-flash-latest")
        return [first] + [m for m in chain if m != first]
    if prov == "groq":  # Groq renames and retires models: the first one this key can use answers
        chosen = os.getenv("GROQ_MODEL", "")
        return list(dict.fromkeys(filter(None, [chosen, *GROQ_MODELS])))
    return [os.getenv("OLLAMA_MODEL", "qwen2.5:7b")]


def model_for(purpose: str, prov: str | None = None) -> str:
    """The first model that still has quota today."""
    chain = models_for(purpose, prov)
    conn = db.connect()
    try:
        for m in chain:
            calls, exhausted = db.llm_calls_today(conn, m)
            if not exhausted and calls < limits_for(m)["rpd"]:
                return m
    finally:
        conn.close()
    return chain[-1]


def limits_for(model: str) -> dict:
    s = _llm_settings()
    return {**DEFAULT_LIMITS, **s.get("default_limits", {}), **s.get("limits", {}).get(model, {})}


def _acquire(model: str, local: bool):
    """Blocks until this model may be called again; raises QuotaExhausted at the daily limit."""
    if local:
        return
    lim = limits_for(model)
    conn = db.connect()
    try:
        allowed = limits.current()["ai_calls"]
        if allowed and db.llm_calls_total_today(conn) >= allowed:
            raise LimitReached(f"today's limit of {allowed} AI requests for this account is reached (set by the site owner)")
        calls, exhausted = db.llm_calls_today(conn, model)
        if exhausted or calls >= lim["rpd"]:
            raise QuotaExhausted(f"daily limit reached for {model} ({calls}/{lim['rpd']})")
        while True:
            runtime.check_stop()
            with _lock:
                now = time.time()
                window = _windows[model]
                while window and now - window[0] >= 60:
                    window.popleft()
                if len(window) < lim["rpm"]:
                    window.append(now)
                    break
                wait = 60 - (now - window[0]) + 0.5
            runtime.wait(min(wait, 3))
        db.llm_record(conn, model)
    finally:
        conn.close()


def _retry_after(msg: str) -> float | None:
    m = re.search(r"retry(?:Delay)?['\"]?\s*[:=]?\s*['\"]?(?:in\s*)?([\d.]+)\s*s", msg, re.I)
    return float(m.group(1)) if m else None


def _parse_json(text: str):
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
        if start >= 0:
            end = max(text.rfind("}"), text.rfind("]"))
            return json.loads(text[start:end + 1])
        raise


def _gemini(model: str, system: str, user: str, image: bytes | None) -> str:
    from google import genai
    from google.genai import errors, types

    key = config.secret("GEMINI_API_KEY")
    if not key:
        raise LLMError("Gemini API key is not set (Setup page)")
    with _lock:
        client = _gemini_clients.get(key) or _gemini_clients.setdefault(  # the API version the model names belong to
            key, genai.Client(api_key=key, http_options=types.HttpOptions(
                api_version="v1beta", timeout=(CALL_TIMEOUT + 10) * 1000)))  # ms: a dropped call frees its thread
    parts = [user]
    if image:
        mime = "image/jpeg" if image.startswith(bytes([0xFF, 0xD8])) else "image/png"
        parts.append(types.Part.from_bytes(data=image, mime_type=mime))
    cfg = dict(system_instruction=system, response_mime_type="application/json", temperature=0.2)
    # Deep "thinking" makes newer models take minutes per answer; form filling does not need it.
    level = str(_llm_settings().get("thinking_level", "low")).upper()
    if level in ("MINIMAL", "LOW", "MEDIUM", "HIGH") and model not in _no_thinking_config:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_level=level)
    try:
        resp = client.models.generate_content(
            model=model, contents=parts, config=types.GenerateContentConfig(**cfg))
    except errors.APIError as e:
        msg = str(e)
        if getattr(e, "code", None) == 429 or "RESOURCE_EXHAUSTED" in msg:
            raise _RateLimited(msg, _retry_after(msg), daily="PerDay" in msg or "per day" in msg.lower())
        if getattr(e, "code", None) == 404:
            raise ModelMissing(f"{model} is not available for this key") from e
        if getattr(e, "code", None) == 401 or "API_KEY_INVALID" in msg or "API key not valid" in msg:
            set_key_bad(True)
            raise KeyInvalid(KEY_BAD_MESSAGE) from e
        if "thinking_config" in cfg and getattr(e, "code", None) == 400 and "think" in msg.lower():
            _no_thinking_config.add(model)  # this model does not accept the setting; never send it again
            return _gemini(model, system, user, image)
        raise
    return resp.text or ""


def _groq(model: str, system: str, user: str, image: bytes | None) -> str:
    key = config.secret("GROQ_API_KEY")
    if not key:
        raise LLMError("GROQ_API_KEY is not set")
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        },
        timeout=120,
    )
    if resp.status_code == 429:
        ra = resp.headers.get("retry-after")
        raise _RateLimited(resp.text, float(ra) if ra else None, daily="per day" in resp.text.lower())
    if not resp.ok:  # Groq's own message, e.g. that a model does not exist
        raise RuntimeError(f"{resp.status_code} {resp.text[:300]}")
    return resp.json()["choices"][0]["message"]["content"]


def _ollama(model: str, system: str, user: str, image: bytes | None) -> str:
    resp = requests.post(
        os.getenv("OLLAMA_URL", "http://localhost:11434") + "/api/chat",
        json={
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.2},
        },
        timeout=600,
    )
    resp.raise_for_status()
    return resp.json()["message"]["content"]


_PROVIDERS = {"gemini": _gemini, "groq": _groq, "ollama": _ollama}


def _call(prov: str, model: str, system: str, user: str, image: bytes | None):
    fn = _PROVIDERS.get(prov)
    if fn is None:
        raise LLMError(f"unknown LLM provider {prov!r}; use gemini, groq or ollama")
    last_err = None
    busy = 0
    for _ in range(MAX_RETRIES):
        _acquire(model, local=prov == "ollama")
        try:
            # Stop ends the wait at once, and a server that never answers can't hold the run forever
            text = runtime.call(fn, model, system, user, image if prov == "gemini" else None,
                                timeout=600 if prov == "ollama" else CALL_TIMEOUT)
            return _parse_json(text)
        except runtime.CallTimeout as e:
            raise Busy(f"{model} did not answer in {CALL_TIMEOUT}s") from e
        except json.JSONDecodeError as e:
            last_err = e
            user += "\n\nYour previous reply was not valid JSON. Reply with JSON only."
        except _RateLimited as e:
            last_err = e
            if e.daily:
                conn = db.connect()
                db.llm_record(conn, model, exhausted=True)
                conn.close()
                raise QuotaExhausted(f"daily free quota used up for {model}")
            wait = e.retry_after or 30
            print(f"  [llm] {model} rate limited, waiting {wait:.0f}s")
            runtime.wait(int(wait) + 1)
        except (requests.ConnectionError, requests.Timeout) as e:
            last_err = e
            runtime.wait(10)
        except (LLMError, runtime.StopRequested):
            raise
        except Exception as e:
            msg = str(e)
            if any(code in msg for code in ("500", "502", "503", "504", "UNAVAILABLE", "overloaded", "high demand")):
                last_err = e
                busy += 1
                if busy >= 2:  # overloaded on a second try too: another model is more likely to answer
                    raise Busy(f"{model} is busy right now") from e
                runtime.wait(5)
                continue
            raise LLMError(msg) from e
    raise LLMError(f"LLM failed after {MAX_RETRIES} attempts: {last_err}")


def _groq_first(purpose: str, system: str, user: str):
    """The first Groq model that this key can use (a model Groq retired or does not offer is skipped)."""
    last = None
    for model in models_for(purpose, "groq"):
        try:
            return _call("groq", model, system, user, None)
        except LLMError as e:
            if not re.search(r"model.{0,40}(not found|not exist|decommissioned|not available|access)", str(e), re.I):
                raise
            last = e
    raise last or LLMError("no Groq model is available")


def ask_json(system: str, user: str, image: bytes | None = None, purpose: str = "agent", prov: str | None = None):
    """Sends one prompt and returns the parsed JSON reply.

    purpose 'agent' uses the stronger model, 'scoring' the cheaper one, 'form' (Easy Apply) the fast one first.
    prov forces a provider (key tests).
    """
    prov = prov or provider()
    if prov == "groq":
        return _groq_first(purpose, system, user)
    chain = models_for(purpose, prov)
    start = model_for(purpose, prov)  # skip models already used up today
    chain = _fresh_first(chain[chain.index(start):] if start in chain else chain)
    busy, missing = [], []
    i = 0
    while i < len(chain):
        model = chain[i]
        try:
            answer = _call(prov, model, system, user, image)
            _busy_until.pop(model, None)
            if prov == "gemini":
                set_key_bad(False)  # the key works (again)
            return answer
        except LimitReached:
            raise
        except KeyInvalid:
            if prov != "groq" and config.secret("GROQ_API_KEY"):  # every Gemini model would refuse it: use Groq
                print("  [llm] the Gemini key is not valid, switching to Groq")
                return _groq_first(purpose, system, user)
            raise
        except ModelMissing:
            missing.append(model)
            if i + 1 == len(chain):  # none left for this task: the other task's models
                chain += [m for m in models_for("agent" if purpose != "agent" else "scoring", prov) if m not in chain]
            if i + 1 < len(chain):
                print(f"  [llm] {model} is not available for this key, switching to {chain[i + 1]}")
        except Busy:
            busy.append(model)
            _busy_until[model] = time.time() + BUSY_COOLDOWN
            if i + 1 == len(chain):  # the models for this task are all busy: the other task's models may not be
                chain += _fresh_first([m for m in models_for("agent" if purpose != "agent" else "scoring", prov)
                                       if m not in chain])
            if i + 1 < len(chain):
                print(f"  [llm] {model} is busy right now, switching to {chain[i + 1]}")
        except QuotaExhausted:
            if i + 1 < len(chain):
                print(f"  [llm] {model} daily quota used up, switching to {chain[i + 1]}")
        i += 1
    if prov != "groq" and config.secret("GROQ_API_KEY"):
        why = "busy" if busy else "not available for this key" if missing and len(missing) == len(chain) else "used up for today"
        print(f"  [llm] all Gemini models {why}, switching to Groq")
        return _groq_first(purpose, system, user)
    if missing and len(missing) == len(chain):
        raise LLMError(f"none of the Gemini models in Settings is available for this key ({', '.join(chain)})")
    if busy:
        raise Busy(f"Gemini is busy right now (tried {', '.join(chain)})")
    raise QuotaExhausted(f"daily free quota used up for all models ({', '.join(chain)})")


def usage_summary() -> list[dict]:
    """Today's calls per model, for the UI."""
    conn = db.connect()
    try:
        rows = db.llm_usage_today(conn)
    finally:
        conn.close()
    out = []
    for r in rows:
        lim = limits_for(r["model"])
        out.append({"model": r["model"], "calls": r["calls"], "rpd": lim["rpd"], "rpm": lim["rpm"],
                    "exhausted": bool(r["exhausted"])})
    return out
