import json

import pytest

from chitragupta import llm
from chitragupta.settings import set_config, set_secret


class FakeHttp:
    """Records requests; answers with canned JSON."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, method, url, headers, body, timeout_s):
        self.requests.append({"method": method, "url": url, "headers": headers,
                              "body": json.loads(body) if body else None})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def gemini_reply(text, prompt_tokens=1000, output_tokens=200):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": prompt_tokens, "candidatesTokenCount": output_tokens}}


def test_gemini_structured_call_sends_schema_and_key_in_header():
    http = FakeHttp(gemini_reply('{"summary": "ok"}'))
    result = llm.gemini_generate("KEY", "gemini-2.5-flash-lite", "Do it", "transcript", schema={"type": "object"},
                                 http=http)
    assert result.data == {"summary": "ok"} and (result.input_tokens, result.output_tokens) == (1000, 200)
    req = http.requests[0]
    assert req["url"].endswith("/v1beta/models/gemini-2.5-flash-lite:generateContent")
    assert "KEY" not in req["url"] and req["headers"]["x-goog-api-key"] == "KEY"
    assert req["body"]["generationConfig"] == {"responseMimeType": "application/json",
                                               "responseJsonSchema": {"type": "object"}}
    assert req["body"]["systemInstruction"]["parts"][0]["text"] == "Do it"
    assert req["body"]["contents"][0]["parts"][0]["text"] == "transcript"


def test_gemini_text_call_has_no_schema():
    http = FakeHttp(gemini_reply("  Focus on ORB.  "))
    assert llm.gemini_generate("KEY", "m", "p", "c", http=http).text == "Focus on ORB."
    assert "generationConfig" not in http.requests[0]["body"]


def test_gemini_blocked_or_empty_reply_is_an_error():
    with pytest.raises(RuntimeError, match="SAFETY"):
        llm.gemini_generate("K", "m", "p", "c", http=FakeHttp({"candidates": [{"finishReason": "SAFETY"}]}))
    assert llm.gemini_generate("K", "m", "p", "c", schema={}, http=FakeHttp(gemini_reply("sorry"))).data is None


def test_gemini_error_message_never_contains_the_key():
    error = llm.HttpError(403, '{"error": {"message": "API key not valid. Please pass a valid API key."}}')
    with pytest.raises(RuntimeError) as caught:
        llm.gemini_generate("SECRET123", "m", "p", "c", http=FakeHttp(error))
    assert "API key not valid" in str(caught.value) and "SECRET123" not in str(caught.value)


def test_list_models_keeps_text_generation_models_cheapest_flash_first():
    http = FakeHttp({"models": [
        {"name": "models/gemini-2.5-pro", "displayName": "Gemini 2.5 Pro", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
        {"name": "models/gemini-2.5-flash", "displayName": "Gemini 2.5 Flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-2.5-flash-lite", "displayName": "Gemini 2.5 Flash-Lite", "supportedGenerationMethods": ["generateContent", "countTokens"]},
        {"name": "models/gemini-2.5-flash-preview-tts", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/imagen-4", "supportedGenerationMethods": ["predict"]},
    ], "nextPageToken": "p2"}, {"models": [
        {"name": "models/gemini-2.0-flash-001", "displayName": "Gemini 2.0 Flash", "supportedGenerationMethods": ["generateContent"]},
    ]})
    models = llm.list_gemini_models("KEY", http=http)
    assert [m["id"] for m in models] == ["gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash-001", "gemini-2.5-pro"]
    assert models[0]["price"] == llm.GEMINI_PRICES["gemini-2.5-flash-lite"]
    assert "pageToken=p2" in http.requests[1]["url"]


def test_cost_from_tokens_and_unknown_models_cost_nothing():
    assert llm.cost_usd("gemini-2.5-flash-lite", 1_000_000, 1_000_000) == pytest.approx(0.50)
    assert llm.cost_usd("some-future-model", 10_000, 10_000) == 0.0


def test_provider_switch_and_readiness(tmp_path):
    assert llm.provider(tmp_path) == "claude"
    set_config(tmp_path, "ai_provider", "gemini")
    assert llm.provider(tmp_path) == "gemini"
    assert llm.ready(tmp_path) is False  # no key yet
    set_secret(tmp_path, "GEMINI_API_KEY", "k")
    assert llm.ready(tmp_path) is True
    with pytest.raises(ValueError):
        set_config(tmp_path, "ai_provider", "openai")


def test_gemini_extractor_logs_spend_with_model_and_tokens(tmp_path, monkeypatch):
    set_config(tmp_path, "ai_provider", "gemini")
    set_config(tmp_path, "gemini_model", "gemini-2.5-flash-lite")
    set_secret(tmp_path, "GEMINI_API_KEY", "k")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    http = FakeHttp(gemini_reply('{"summary": "x"}', 2_000_000, 0))
    extract = llm.extractor(tmp_path, http=http, label="2026-11-20-1000")
    assert extract("p", "t", schema={"type": "object"}) == {"summary": "x"}
    record = json.loads((tmp_path / "spend.jsonl").read_text().splitlines()[-1])
    assert record["service"] == "gemini" and record["model"] == "gemini-2.5-flash-lite"
    assert record["meeting"] == "2026-11-20-1000" and record["input_tokens"] == 2_000_000
    assert record["cost_inr"] == pytest.approx(0.20 * llm.USD_INR, rel=1e-3)


def test_claude_provider_uses_the_cli_runner(tmp_path):
    assert llm.extractor(tmp_path) is llm.run_claude


def test_gemini_copilot_sends_transcripts_and_logs_spend(tmp_path):
    from chitragupta.copilot import GeminiBackend, ask, build_prompt
    from chitragupta.home import register_project

    folder = tmp_path / "proj"
    folder.mkdir()
    sakshi = register_project(tmp_path, folder).sakshi
    meeting = sakshi / "meetings" / "2026-11-20-1000"
    meeting.mkdir(parents=True)
    (meeting / "transcript.md").write_text("[00:05] **Alex:** Ship by Friday.")
    set_secret(tmp_path, "GEMINI_API_KEY", "k")
    sent = {}

    def generate(key, model, prompt, content, schema, timeout_s):
        sent.update(prompt=prompt, content=content)
        return llm.Reply("Friday [2026-11-20-1000 00:05]", None, 100, 10)

    backend = GeminiBackend(tmp_path, generate=generate)
    events = list(ask(backend, sakshi, build_prompt(sakshi, "When do we ship?")))
    assert [(e.kind, e.text) for e in events] == [("text", "Friday [2026-11-20-1000 00:05]")]
    assert "Ship by Friday" in sent["content"] and "Grep" not in sent["prompt"] and "When do we ship?" in sent["prompt"]
    assert json.loads((tmp_path / "spend.jsonl").read_text())["meeting"] == "ask:proj"


def test_non_json_reply_is_logged_then_raised(tmp_path):
    set_config(tmp_path, "ai_provider", "gemini")
    set_secret(tmp_path, "GEMINI_API_KEY", "k")
    with pytest.raises(RuntimeError, match="not JSON"):
        llm.extractor(tmp_path, http=FakeHttp(gemini_reply("sorry")))("p", "t", schema={})
    assert (tmp_path / "spend.jsonl").exists()


def test_settings_reject_bad_keys_and_models(tmp_path):
    with pytest.raises(ValueError):
        set_secret(tmp_path, "GEMINI_API_KEY", "abc\nSARVAM_API_KEY=evil")
    with pytest.raises(ValueError):
        set_config(tmp_path, "gemini_model", "../../v1/evil")
    with pytest.raises(ValueError):
        set_config(tmp_path, "usd_inr", "nan")
