"""The only file that talks to the AI. Swap provider or model here."""
import base64
import json
import anthropic
from django.conf import settings


def file_block(data: bytes, media_type: str):
    kind = "document" if media_type == "application/pdf" else "image"
    return {"type": kind, "source": {"type": "base64", "media_type": media_type,
                                     "data": base64.standard_b64encode(data).decode()}}


def _run(system, content, max_tokens, effort, schema=None):
    client = anthropic.Anthropic(max_retries=4, timeout=900)
    config = {"effort": effort}
    if schema:
        config["format"] = {"type": "json_schema", "schema": schema}
    # The best model can decline some topics (e.g. parts of biology); retry those on the fallback.
    for model in dict.fromkeys([settings.AI_MODEL, settings.AI_FALLBACK_MODEL]):
        with client.messages.stream(model=model, max_tokens=max_tokens, system=system,
                                    messages=[{"role": "user", "content": content}],
                                    output_config=config) as stream:
            msg = stream.get_final_message()
        if msg.stop_reason != "refusal":
            break
    if msg.stop_reason in ("max_tokens", "refusal"):
        raise RuntimeError(f"AI stopped early: {msg.stop_reason}")
    return "".join(b.text for b in msg.content if b.type == "text")


def ask_json(system, content, schema, max_tokens=64000, effort="high"):
    return json.loads(_run(system, content, max_tokens, effort, schema))


def ask_text(system, content, max_tokens=32000, effort="low"):
    return _run(system, content, max_tokens, effort)
