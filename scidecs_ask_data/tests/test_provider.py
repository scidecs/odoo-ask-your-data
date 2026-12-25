# -*- coding: utf-8 -*-
import json
from unittest.mock import patch

import requests

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from ..models import ask_provider
from ..models.ask_engine import SCHEMA
from ..models.ask_provider import ProviderError, get_param, parse_json, set_param
from .common import FAKE_KEY, AskDataCase


class FakeResponse:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        if isinstance(self.body, str):
            raise ValueError("not JSON")
        return self.body


@tagged("post_install", "-at_install")
class TestProvider(AskDataCase):

    def call(self, provider, body, status=200, schema=SCHEMA):
        set_param(self.env, "provider", provider)
        set_param(self.env, "api_key.%s" % provider, FAKE_KEY)
        if provider == "openai_compatible":
            set_param(self.env, "base_url", "http://ai.test/v1")
            set_param(self.env, "api_key_url", "http://ai.test/v1")
            set_param(self.env, "model.openai_compatible", "local-model")
        answer = body if isinstance(body, Exception) else FakeResponse(body, status)
        effect = {"side_effect": answer} if isinstance(body, Exception) else {"return_value": answer}
        with patch.object(ask_provider.requests, "post", **effect) as post:
            try:
                return self.env["ask.data.provider"]._complete("SYSTEM", "PROMPT", schema)
            finally:
                self.url = post.call_args[0][0]
                self.sent = post.call_args[1]

    def test_gemini(self):
        text = self.call("gemini", {"candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}, {"text": "{}"}]}}]})
        self.assertEqual(text, "{}")
        self.assertIn("generativelanguage.googleapis.com", self.url)
        self.assertNotIn(FAKE_KEY, self.url)
        self.assertEqual(self.sent["headers"]["x-goog-api-key"], FAKE_KEY)
        body = json.loads(self.sent["data"])
        self.assertEqual(body["generationConfig"]["responseFormat"]["text"]["schema"], SCHEMA)
        self.assertFalse(self.sent["allow_redirects"])

    def test_openai(self):
        self.assertEqual(self.call("openai", {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}), "{}")
        self.assertEqual(self.sent["headers"]["Authorization"], "Bearer " + FAKE_KEY)
        self.assertTrue(json.loads(self.sent["data"])["response_format"]["json_schema"]["strict"])
        for choice in ({"message": {"refusal": "no"}}, {"message": {"content": "{"}, "finish_reason": "length"}):
            with self.assertRaises(ProviderError):
                self.call("openai", {"choices": [choice]})

    def test_anthropic(self):
        self.assertEqual(self.call("anthropic", {"stop_reason": "end_turn", "content": [
            {"type": "thinking", "thinking": ""}, {"type": "text", "text": "{}"}]}), "{}")
        body = json.loads(self.sent["data"])
        self.assertEqual(body["output_config"]["format"]["schema"], SCHEMA)
        self.assertEqual(self.sent["headers"]["x-api-key"], FAKE_KEY)
        for stop in ("refusal", "max_tokens"):
            with self.assertRaises(ProviderError):
                self.call("anthropic", {"stop_reason": stop, "content": []})
        self.assertEqual(self.call("anthropic", {"stop_reason": "schema_enforcement_failed", "content": [
            {"type": "text", "text": "junk"}]}), "")

    def test_compatible_server(self):
        self.assertEqual(self.call("openai_compatible", {"choices": [{"message": {"content": "{}"}}]}), "{}")
        self.assertEqual(self.url, "http://ai.test/v1/chat/completions")
        self.assertIn("JSON schema", json.loads(self.sent["data"])["messages"][0]["content"])
        # A key entered for one server is not sent to another.
        set_param(self.env, "base_url", "http://elsewhere.test/v1")
        self.assertFalse(self.env["ask.data.provider"]._config()["api_key"])

    def test_errors_are_readable_and_hide_the_key(self):
        for body, status in [({"error": {"message": "bad key " + FAKE_KEY}}, 401), ({"error": "slow down"}, 429),
                             ({"error": {"message": "echo " + FAKE_KEY}}, 400), ("<html>", 502), ("<html>", 200), ({}, 302),
                             ([], 200), ({}, 200), (requests.ConnectionError("x " + FAKE_KEY), 0), (requests.Timeout(), 0)]:
            with self.assertRaises(ProviderError) as caught:
                self.call("openai", body, status)
            self.assertNotIn(FAKE_KEY, str(caught.exception))

    def test_parse_json(self):
        self.assertEqual(parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_json('Here you go: {"a": 1} Enjoy'), {"a": 1})
        with self.assertRaises(ValueError):
            parse_json("no json here")

    # ---------------------------------------------------------------- settings
    def test_settings_keep_the_key_private(self):
        Settings = self.env["ask.data.settings"]
        settings = Settings.create({"provider": "openai", "api_key": "new-fake-key", "ai_model": "some-model"})
        settings.action_save()
        self.assertEqual(get_param(self.env, "api_key.openai"), "new-fake-key")
        self.assertEqual(self.env["ask.data.provider"]._config()["model"], "some-model")
        self.assertFalse(Settings._fields["api_key"].store)
        again = Settings.create({"provider": "openai"})
        self.assertNotIn("new-fake-key", str(again.read()))
        self.assertTrue(again.key_saved)
        again.action_save()
        self.assertEqual(get_param(self.env, "api_key.openai"), "new-fake-key", "An empty key keeps the saved one")
        again.remove_key = True
        again.action_save()
        self.assertFalse(get_param(self.env, "api_key.openai"))

    def test_settings_check_input(self):
        Settings = self.env["ask.data.settings"]
        for values in ({"provider": "openai_compatible", "base_url": "ftp://x", "ai_model": "m"},
                       {"provider": "openai_compatible", "base_url": "http://x/v1", "ai_model": False},
                       {"ai_model": "../../evil?x="}, {"daily_limit": -1}, {"max_rows": 0}, {"max_rows": 5000}):
            with self.assertRaises(UserError, msg=values):
                Settings.create(values).action_save()

    def test_settings_connection_test(self):
        settings = self.env["ask.data.settings"].create({"provider": "gemini"})
        self.fake_ai("OK")
        settings.action_test()
        self.assertIn("OK", settings.test_ok)
        self.fake_ai(ProviderError("The key was refused"))
        settings.action_test()
        self.assertEqual((settings.test_ok, settings.test_error), (False, "The key was refused"))

    def test_settings_and_log_are_for_administrators(self):
        for model in ("ask.data.settings", "ask.data.request"):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.user).search([])
        with self.assertRaises(AccessError):
            self.partner_config.with_user(self.user).hint = "x"
        self.env["ask.data.model"].with_context(active_test=False).search([]).unlink()
        self.env["ask.data.settings"].create({}).action_add_models()
        self.assertIn("res.partner", self.env["ask.data.model"].search([]).mapped("model"))
        self.env["ask.data.model"].action_add_suggested()
