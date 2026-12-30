"""The only file that talks to AI models.

settings.AI_CHAIN lists "provider:model" entries, best first. Each request goes to the first one
that has a key, can read the input, and answers correctly; otherwise the next one is tried.
"""
import base64
import io
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import anthropic
from django.conf import settings
from pypdf import PdfReader

log = logging.getLogger(__name__)

# OpenAI-compatible services: (base URL, API key variable, can look at images)
OPENAI_STYLE = {
    "puter": ("https://api.puter.com/puterai/openai/v1", "PUTER_AUTH_TOKEN", False),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", False),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", True),
    "local": ("", "", False),  # base URL from LOCAL_AI_URL (e.g. Ollama)
}
_resting = {}  # entry -> time until which it is skipped after hitting a rate limit


class Skip(Exception):
    """This model cannot take this request (no key, or it cannot read the file)."""


class Answer(dict):
    """A JSON reply that remembers which model wrote it."""
    model = ""


def file_block(data: bytes, media_type: str):
    kind = "document" if media_type == "application/pdf" else "image"
    return {"type": kind, "source": {"type": "base64", "media_type": media_type,
                                     "data": base64.standard_b64encode(data).decode()}}


def trusted(model):
    """May this model's text reach students without an admin reading it first?"""
    return not model or model.split(":", 1)[0] in settings.AI_TRUSTED


def chain():
    """Configured entries that have what they need (a key or a local address)."""
    out = []
    for entry in settings.AI_CHAIN:
        provider, _, model = entry.partition(":")
        key = {"claude": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}.get(provider)
        if provider in OPENAI_STYLE:
            key = OPENAI_STYLE[provider][1] or "LOCAL_AI_URL"
        if model and key and os.environ.get(key):
            out.append(entry)
    return out


# ---- providers ----------------------------------------------------------------------------

def _post(url, body, headers):
    req = urllib.request.Request(url, json.dumps(body).encode(), {
        "Content-Type": "application/json", "User-Agent": "EasyCrack/1.0", **headers})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        e.msg = f"{e.msg}: {e.read(400).decode('utf-8', 'replace')}"
        raise


def _claude(model, system, content, max_tokens, effort, schema):
    client = anthropic.Anthropic(max_retries=2, timeout=900)
    config = {"effort": effort}
    if schema:
        config["format"] = {"type": "json_schema", "schema": schema}
    with client.messages.stream(model=model, max_tokens=max_tokens, system=system,
                                messages=[{"role": "user", "content": content}],
                                output_config=config) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason in ("max_tokens", "refusal"):
        raise RuntimeError(f"stopped early: {msg.stop_reason}")
    return "".join(b.text for b in msg.content if b.type == "text")


def _gemini(model, system, content, max_tokens, effort, schema):
    parts = [{"text": b["text"]} if b["type"] == "text" else
             {"inlineData": {"mimeType": b["source"]["media_type"], "data": b["source"]["data"]}}
             for b in content]
    config = {"maxOutputTokens": min(max_tokens, 65536)}
    if schema:
        config.update(responseMimeType="application/json", responseJsonSchema=schema)
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": config}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
              body, {"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    candidate = (r.get("candidates") or [{}])[0]
    if candidate.get("finishReason") != "STOP":
        raise RuntimeError(f"stopped early: {candidate.get('finishReason') or r.get('promptFeedback')}")
    return "".join(p.get("text", "") for p in candidate["content"]["parts"] if not p.get("thought"))


def _pdf_text(data):
    """Text of a PDF for models that cannot read the file itself. Scans are not good enough."""
    pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(base64.b64decode(data))).pages]
    garbled = any("(cid:" in t or len(re.findall(r"H\$|Ho\$|\\\$", t)) > 5 for t in pages)
    if garbled or any(len(t.strip()) < 80 for t in pages):
        raise Skip("this PDF is scanned or uses an old Hindi font")
    return "\n\n".join(pages)


def _openai_style(provider, model, system, content, max_tokens, effort, schema):
    base, key, vision = OPENAI_STYLE[provider]
    base = base or os.environ["LOCAL_AI_URL"].rstrip("/")
    parts = []
    for b in content:
        if b["type"] == "text":
            parts.append({"type": "text", "text": b["text"]})
        elif b["type"] == "document":
            parts.append({"type": "text", "text": _pdf_text(b["source"]["data"])})
        elif vision:
            s = b["source"]
            parts.append({"type": "image_url", "image_url": {"url": f"data:{s['media_type']};base64,{s['data']}"}})
        else:
            raise Skip("cannot look at images")
    if all(p["type"] == "text" for p in parts):
        parts = "\n\n".join(p["text"] for p in parts)
    body = {"model": model, "messages": [{"role": "user", "content": parts}]}
    if schema:
        system += "\n\nReply with only one JSON object matching this JSON Schema:\n" + json.dumps(schema)
        body["response_format"] = {"type": "json_schema", "json_schema": {
            "name": "reply", "strict": True, "schema": schema}}
    if system:
        body["messages"].insert(0, {"role": "system", "content": system})
    if provider == "puter":
        body["max_tokens"] = min(max_tokens, 32000)
    headers = {"Authorization": f"Bearer {os.environ[key]}"} if key else {}
    r = _post(f"{base}/chat/completions", body, headers)
    choice = r["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise RuntimeError(f"stopped early: {choice.get('finish_reason')}")
    return choice["message"]["content"] or ""


# ---- checking and fallback ----------------------------------------------------------------

def _check(value, schema, path="reply"):
    """Smaller models do not always follow the schema, so verify before anything is saved."""
    kind = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}[schema["type"]]
    if not isinstance(value, kind) or ("enum" in schema and value not in schema["enum"]):
        raise ValueError(f"bad value at {path}")
    if kind is dict:
        for name in schema["required"]:
            if name not in value:
                raise ValueError(f"missing {path}.{name}")
            _check(value[name], schema["properties"][name], f"{path}.{name}")
    elif kind is list:
        for i, item in enumerate(value):
            _check(item, schema["items"], f"{path}[{i}]")


def _parse(text, schema):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"^\s*```(?:json)?|```\s*$", "", text.strip())
    data = json.loads(text)
    _check(data, schema)
    return data


def _call(entry, *args):
    provider, model = entry.split(":", 1)
    if provider == "claude":
        return _claude(model, *args)
    if provider == "gemini":
        return _gemini(model, *args)
    return _openai_style(provider, model, *args)


def _run(system, content, max_tokens, effort, schema=None):
    ready = chain()
    if not ready:
        raise RuntimeError("No AI model is set up. Add at least one API key in .env")
    awake = [e for e in ready if _resting.get(e, 0) < time.time()]
    failures = []
    for entry in awake or ready:
        try:
            text = _call(entry, system, content, max_tokens, effort, schema)
            if schema:
                answer = Answer(_parse(text, schema))
                answer.model = entry
                return answer
            if not text.strip():
                raise RuntimeError("empty reply")
            return text
        except Exception as e:  # any failure: try the next model
            if {402, 429} & {getattr(e, "code", None), getattr(e, "status_code", None)}:
                _resting[entry] = time.time() + 120
            failures.append(f"{entry}: {str(e)[:150]}")
            log.warning("AI model failed, trying the next. %s", failures[-1])
    raise RuntimeError("All AI models failed. " + " | ".join(failures))


def ask_json(system, content, schema, max_tokens=64000, effort="high"):
    return _run(system, content, max_tokens, effort, schema)


def ask_text(system, content, max_tokens=32000, effort="low"):
    return _run(system, content, max_tokens, effort)
