import base64
import io
import json
import os
import urllib.error
from unittest import mock
from django.test import SimpleTestCase, override_settings
from pypdf import PdfWriter
from core.services import llm

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string", "enum": ["A", "B"]}},
          "required": ["answer"], "additionalProperties": False}
CHAIN = ["claude:best", "gemini:free", "groq:small"]
ASK = [{"type": "text", "text": "q"}]


def gemini_reply(text):
    return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]}


def openai_reply(text):
    return {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}


def keys(**values):
    empty = dict.fromkeys(["ANTHROPIC_API_KEY", "PUTER_AUTH_TOKEN", "GEMINI_API_KEY", "GROQ_API_KEY",
                           "OPENROUTER_API_KEY", "LOCAL_AI_URL"], "")
    return mock.patch.dict(os.environ, {**empty, **values})


@override_settings(AI_CHAIN=CHAIN, AI_TRUSTED=["claude"])
class ChainTests(SimpleTestCase):
    def setUp(self):
        llm._resting.clear()

    def test_models_without_a_key_are_skipped(self):
        with keys(GEMINI_API_KEY="g"), mock.patch.object(llm, "_claude") as claude, \
                mock.patch.object(llm, "_post", return_value=gemini_reply('{"answer":"A"}')):
            r = llm.ask_json("s", ASK, SCHEMA)
        claude.assert_not_called()
        self.assertEqual((r, r.model), ({"answer": "A"}, "gemini:free"))
        self.assertFalse(llm.trusted(r.model))

    def test_best_model_is_used_first(self):
        with keys(ANTHROPIC_API_KEY="a", GEMINI_API_KEY="g"), \
                mock.patch.object(llm, "_claude", return_value='{"answer":"B"}'), \
                mock.patch.object(llm, "_post") as post:
            r = llm.ask_json("s", ASK, SCHEMA)
        post.assert_not_called()
        self.assertEqual(r.model, "claude:best")

    def test_error_and_bad_reply_move_to_the_next_model(self):
        limit = urllib.error.HTTPError("u", 429, "Too many", {}, None)
        with keys(ANTHROPIC_API_KEY="a", GEMINI_API_KEY="g", GROQ_API_KEY="q"), \
                mock.patch.object(llm, "_claude", side_effect=RuntimeError("no credit")), \
                mock.patch.object(llm, "_post", side_effect=[gemini_reply('{"answer":"Z"}'),
                                                             openai_reply('```json\n{"answer":"A"}\n```')]):
            self.assertEqual(llm.ask_json("s", ASK, SCHEMA).model, "groq:small")
        with keys(GEMINI_API_KEY="g", GROQ_API_KEY="q"):
            with mock.patch.object(llm, "_post", side_effect=[limit, openai_reply('{"answer":"A"}')]):
                llm.ask_json("s", ASK, SCHEMA)
            with mock.patch.object(llm, "_post", return_value=openai_reply('{"answer":"A"}')) as post:
                llm.ask_json("s", ASK, SCHEMA)
            self.assertEqual(post.call_count, 1)  # the rate-limited model is rested
            self.assertIn("groq", post.call_args.args[0])

    def test_all_failing_or_no_key_says_why(self):
        with keys(), self.assertRaisesRegex(RuntimeError, "Add at least one API key"):
            llm.ask_text("s", ASK)
        with keys(GEMINI_API_KEY="g"), mock.patch.object(llm, "_post", side_effect=OSError("offline")):
            with self.assertRaisesRegex(RuntimeError, "gemini:free: offline"):
                llm.ask_text("s", ASK)

    def test_text_only_model_is_not_given_a_scan(self):
        w, out = PdfWriter(), io.BytesIO()
        w.add_blank_page(100, 100)
        w.write(out)
        scan = [llm.file_block(out.getvalue(), "application/pdf")]
        photo = [llm.file_block(b"x", "image/png")]
        with keys(GROQ_API_KEY="q"), mock.patch.object(llm, "_post") as post:
            for blocks in (scan, photo):
                with self.assertRaises(RuntimeError):
                    llm.ask_text("s", blocks)
        post.assert_not_called()

    def test_gemini_gets_the_file_itself(self):
        with keys(GEMINI_API_KEY="g"), \
                mock.patch.object(llm, "_post", return_value=gemini_reply("words")) as post:
            llm.ask_text("s", [llm.file_block(b"x", "image/png")])
        part = post.call_args.args[1]["contents"][0]["parts"][0]
        self.assertEqual(base64.b64decode(part["inlineData"]["data"]), b"x")

    @override_settings(AI_CHAIN=["puter:claude-fable-5-2", "gemini:free"])
    def test_puter_allowance_used_up_moves_on(self):
        empty = urllib.error.HTTPError("u", 402, "insufficient_funds", {}, None)
        with keys(PUTER_AUTH_TOKEN="p", GEMINI_API_KEY="g"), \
                mock.patch.object(llm, "_post", side_effect=[empty, gemini_reply("ok")]) as post:
            self.assertEqual(llm.ask_text("s", ASK), "ok")
        self.assertIn("api.puter.com", post.call_args_list[0].args[0])
        self.assertIn("puter:claude-fable-5-2", llm._resting)
