"""Which model writes summaries, the ledger, vocabulary and focus lines: Claude Code (the user's own CLI login) or
Gemini (an API key, billed per token). Both take the same prompt + content and, for structured calls, the same
JSON schema, so ledger validation doesn't care who answered.

Gemini calls go straight to the REST API (no SDK); the key travels in a header, never in a URL or an error message.
Spend is logged per call in spend.jsonl next to Sarvam's, priced from GEMINI_PRICES (USD per 1M tokens, editable;
unknown models are logged with their token counts at cost 0).
"""

import datetime as dt
import json
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from chitragupta.extract import run_claude, run_claude_text

GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash-lite"
USD_INR = 88.0  # default; config usd_inr overrides
# Standard (non-batch) text pricing, USD per 1M tokens (input, output). Published rates move; check
# https://ai.google.dev/gemini-api/docs/pricing and update.
GEMINI_PRICES: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
}
NOT_FOR_TEXT = ("tts", "image", "embedding", "aqa", "live", "native-audio", "veo", "imagen", "learnlm", "robotics")

Http = Callable[[str, str, dict, bytes | None, float], dict]


class HttpError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.body = body


def urllib_http(method: str, url: str, headers: dict, body: bytes | None, timeout_s: float) -> dict:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise HttpError(error.code, error.read().decode("utf-8", "replace")) from None


@dataclass(frozen=True)
class Reply:
    text: str
    data: dict | None
    input_tokens: int
    output_tokens: int


def _api_error(error: HttpError, key: str) -> RuntimeError:
    try:
        message = json.loads(error.body)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        message = error.body[:300]
    return RuntimeError(f"Gemini API error {error.status}: {message}".replace(key, "***"))


def gemini_generate(key: str, model: str, prompt: str, content: str, schema: dict | None = None,
                    timeout_s: float = 600, http: Http = urllib_http) -> Reply:
    """One generateContent call: `prompt` as the system instruction, `content` (transcript etc.) as the user
    turn. With a schema the reply must be JSON matching it."""
    body: dict = {"systemInstruction": {"parts": [{"text": prompt}]},
                  "contents": [{"role": "user", "parts": [{"text": content}]}]}
    if schema is not None:
        body["generationConfig"] = {"responseMimeType": "application/json", "responseJsonSchema": schema}
    try:
        reply = http("POST", f"{GEMINI_API}/models/{model}:generateContent",
                     {"x-goog-api-key": key, "Content-Type": "application/json"},
                     json.dumps(body).encode("utf-8"), timeout_s)
    except HttpError as error:
        raise _api_error(error, key) from None
    candidate = (reply.get("candidates") or [{}])[0]
    text = "".join(part.get("text", "") for part in (candidate.get("content") or {}).get("parts", [])).strip()
    if not text:
        reason = candidate.get("finishReason") or (reply.get("promptFeedback") or {}).get("blockReason") or "empty reply"
        raise RuntimeError(f"Gemini returned no text ({reason})")
    usage = reply.get("usageMetadata") or {}
    data = None
    if schema is not None:
        try:
            data = json.loads(text)
        except ValueError:
            data = None  # billed all the same: the caller logs the spend, then raises
    return Reply(text, data, int(usage.get("promptTokenCount", 0)),
                 int(usage.get("candidatesTokenCount", 0)) + int(usage.get("thoughtsTokenCount", 0)))


def _rank(model_id: str) -> tuple:
    """Cheapest first: flash-lite, flash, then the rest; newer versions first within each."""
    tier = 0 if "flash-lite" in model_id else 1 if "flash" in model_id else 2
    version = [int(x) for x in model_id.split("-")[1].split(".") if x.isdigit()] if model_id.count("-") else []
    return tier, [-v for v in version], "preview" in model_id or "exp" in model_id, model_id


def list_gemini_models(key: str, http: Http = urllib_http) -> list[dict]:
    """Text models the key can call (generateContent), cheapest Flash first, with known prices."""
    models, token = [], ""
    for _ in range(10):
        url = f"{GEMINI_API}/models?pageSize=1000" + (f"&pageToken={urllib.parse.quote(token)}" if token else "")
        try:
            page = http("GET", url, {"x-goog-api-key": key}, None, 30)
        except HttpError as error:
            raise _api_error(error, key) from None
        models += page.get("models", [])
        token = page.get("nextPageToken", "")
        if not token:
            break
    out = []
    for m in models:
        model_id = m.get("name", "").removeprefix("models/")
        if ("generateContent" not in m.get("supportedGenerationMethods", []) or not model_id.startswith("gemini")
                or any(word in model_id for word in NOT_FOR_TEXT)):
            continue
        out.append({"id": model_id, "name": m.get("displayName", model_id), "price": GEMINI_PRICES.get(model_id),
                    "input_limit": m.get("inputTokenLimit")})
    return sorted(out, key=lambda m: _rank(m["id"]))


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = GEMINI_PRICES.get(model, (0.0, 0.0))
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


# ---- choosing the provider -----------------------------------------------------------------------------------

def _config(home: Path) -> dict:
    path = home / "config.toml"
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def provider(home: Path) -> str:
    return _config(home).get("ai_provider", "claude")


def gemini_model(home: Path) -> str:
    return _config(home).get("gemini_model") or DEFAULT_GEMINI_MODEL


def ready(home: Path) -> bool:
    """Can summaries run now? Claude: logged in. Gemini: a key is saved."""
    from chitragupta.settings import claude_status, read_secret

    if provider(home) == "gemini":
        return read_secret(home, "GEMINI_API_KEY") is not None
    return bool(claude_status()["logged_in"])


def _log_spend(home: Path, label: str, model: str, reply: Reply) -> None:
    rate = float(_config(home).get("usd_inr", USD_INR))
    usd = cost_usd(model, reply.input_tokens, reply.output_tokens)
    record = {"date": dt.date.today().isoformat(), "meeting": label, "service": "gemini", "model": model,
              "input_tokens": reply.input_tokens, "output_tokens": reply.output_tokens,
              "cost_usd": round(usd, 5), "cost_inr": round(usd * rate, 4)}
    with (home / "spend.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def gemini_key(home: Path) -> str:
    from chitragupta.settings import read_secret

    key = read_secret(home, "GEMINI_API_KEY")
    if not key:
        raise RuntimeError("No Gemini API key saved (Settings → AI)")
    return key


def extractor(home: Path, http: Http = urllib_http, label: str = "") -> Callable[..., dict]:
    """A structured-call function with run_claude's signature, for the configured provider."""
    if provider(home) != "gemini":
        return run_claude

    def run(prompt: str, transcript: str, timeout_s: int = 1200, schema: dict | None = None) -> dict:
        from chitragupta.extract import SCHEMA

        model = gemini_model(home)
        reply = gemini_generate(gemini_key(home), model, prompt, transcript, schema or SCHEMA, timeout_s, http)
        _log_spend(home, label, model, reply)
        if reply.data is None:
            raise RuntimeError(f"Gemini reply was not JSON: {reply.text[:120]!r}")
        return reply.data

    return run


def texter(home: Path, http: Http = urllib_http, label: str = "") -> Callable[..., str]:
    """A plain-text call function with run_claude_text's signature, for the configured provider."""
    if provider(home) != "gemini":
        return run_claude_text

    def run(prompt: str, content: str, timeout_s: int = 300) -> str:
        model = gemini_model(home)
        reply = gemini_generate(gemini_key(home), model, prompt, content, None, timeout_s, http)
        _log_spend(home, label, model, reply)
        return reply.text

    return run
