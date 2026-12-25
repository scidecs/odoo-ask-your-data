# -*- coding: utf-8 -*-
"""Calls to the AI model the customer chose: Google Gemini, OpenAI, Anthropic Claude or any
OpenAI-compatible server (Ollama, LM Studio, vLLM, OpenRouter ...).

Plain HTTPS with ``requests`` (shipped with Odoo), so the app needs no extra Python packages.
The customer's own API key is used; nothing goes through Scidecs. What is sent is built in
``ask_engine``: the question plus model and field names, never records.
"""
import json
import logging
import re

import requests

from odoo import api, fields, models
from odoo.exceptions import UserError

from . import compat
from .scidecs_usage import config_param, set_config_param

_logger = logging.getLogger(__name__)

P = "scidecs_ask_data."
TIMEOUT = 50

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"
# Server-side fallback after a safety refusal; Claude Haiku has none.
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"

PROVIDERS = [
    ("gemini", "Google Gemini"),
    ("openai", "OpenAI"),
    ("anthropic", "Anthropic Claude"),
    ("openai_compatible", "Local or other (OpenAI-compatible: Ollama, LM Studio, OpenRouter ...)"),
]
# Names from the providers' own documentation, December 2026. Editable in Settings.
DEFAULT_MODELS = {
    "gemini": "gemini-3.8-flash",
    "openai": "gpt-6-luna",
    "anthropic": "claude-opus-5-6",
    "openai_compatible": "",
}
MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,150}$")


class ProviderError(Exception):
    """A message that is safe to show to the user (never contains the key)."""


def get_param(env, key, default=""):
    return config_param(env, P + key, default)


def set_param(env, key, value):
    set_config_param(env, P + key, value)


def parse_json(text):
    """JSON object from a model answer, also when it is wrapped in ``` fences or prose."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


class AskDataProvider(models.AbstractModel):
    _name = "ask.data.provider"
    _description = "Ask Your Data: AI connection"

    # ------------------------------------------------------------------ set-up
    @api.model
    def _config(self):
        provider = get_param(self.env, "provider")
        key = get_param(self.env, "api_key.%s" % provider) if provider else ""
        if provider == "openai_compatible" and get_param(self.env, "api_key_url") != get_param(self.env, "base_url"):
            key = ""  # a key entered for one server is never sent to another
        return {
            "provider": provider,
            "api_key": key,
            "model": get_param(self.env, "model.%s" % provider) or DEFAULT_MODELS.get(provider, ""),
            "base_url": get_param(self.env, "base_url").rstrip("/"),
        }

    @api.model
    def _provider_label(self):
        """Who receives the question, for the notice on the screen; empty when not set up."""
        cfg = self._config()
        if self._problem(cfg):
            return ""
        if cfg["provider"] == "openai_compatible":
            return cfg["base_url"]
        return dict(PROVIDERS)[cfg["provider"]]

    @api.model
    def _problem(self, cfg):
        """Why the connection cannot be used yet, or an empty string."""
        _ = compat.translator(self.env)
        if cfg["provider"] not in DEFAULT_MODELS:
            return _("No AI provider is connected yet. An administrator can add one in Ask Your Data > Configuration > Settings.")
        if cfg["provider"] == "openai_compatible":
            if not re.match(r"^https?://[^\s/]+", cfg["base_url"]):
                return _("The server address of the AI provider is missing in the settings.")
        elif not cfg["api_key"]:
            return _("The API key of the AI provider is missing in the settings.")
        if not MODEL_NAME_RE.match(cfg["model"] or ""):
            return _("The name of the AI model is missing or not valid in the settings.")
        return ""

    # ------------------------------------------------------------------ public
    @api.model
    def _complete(self, system, prompt, schema=None):
        """The model's answer as text. Raises ``ProviderError`` with a message for the user."""
        cfg = self._config()
        problem = self._problem(cfg)
        if problem:
            raise ProviderError(problem)
        return getattr(self, "_call_" + cfg["provider"])(cfg, system, prompt, schema) or ""

    # ------------------------------------------------------------------ transport
    def _post(self, cfg, url, headers, body):
        _ = compat.translator(self.env)
        try:
            # Redirects are not followed, so the key only ever goes to the address above.
            resp = requests.post(url, headers=dict(headers, **{"content-type": "application/json"}),
                                 data=json.dumps(body), timeout=TIMEOUT, allow_redirects=False)
        except requests.Timeout:
            raise ProviderError(_("The AI service did not answer in time. Try again."))
        except (requests.RequestException, ValueError) as err:
            _logger.info("Ask Your Data: AI service not reached (%s)", type(err).__name__)
            raise ProviderError(_("The AI service could not be reached. Check the internet connection and the settings."))
        if resp.status_code in (401, 403):
            raise ProviderError(_("The AI service refused the API key (HTTP %s). Check the key in the settings.", resp.status_code))
        if resp.status_code == 429:
            raise ProviderError(_("The AI service is over its rate limit or credit (HTTP 429). Try again later or check your account there."))
        if resp.status_code >= 300:
            detail = ""
            try:
                err = resp.json().get("error")
                detail = err.get("message") if isinstance(err, dict) else err
            except (ValueError, AttributeError):
                pass
            detail = str(detail or "")[:300]
            if cfg["api_key"]:
                detail = detail.replace(cfg["api_key"], "***")
            raise ProviderError(_("The AI service returned an error (HTTP %(code)s). %(detail)s",
                                  code=resp.status_code, detail=detail))
        try:
            data = resp.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ProviderError(_("The AI service sent an answer that could not be read."))
        return data

    def _declined(self):
        return ProviderError(self.env._("The AI model declined this question. Ask it in other words."))

    def _cut_off(self):
        return ProviderError(self.env._("The AI model's answer was cut off. Ask a shorter question or choose another model."))

    # ------------------------------------------------------------------ Anthropic
    def _call_anthropic(self, cfg, system, prompt, schema):
        body = {
            "model": cfg["model"],
            "max_tokens": 16000,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": prompt}],
        }
        output = {}
        if "haiku-4" not in cfg["model"]:  # Claude Haiku 4.5 has no effort setting
            output["effort"] = "medium"
        if schema:
            output["format"] = {"type": "json_schema", "schema": schema}
        if output:
            body["output_config"] = output
        headers = {"x-api-key": cfg["api_key"], "anthropic-version": ANTHROPIC_VERSION}
        if "haiku" not in cfg["model"]:
            headers["anthropic-beta"] = ANTHROPIC_FALLBACK_BETA
            body["fallbacks"] = "default"
        data = self._post(cfg, ANTHROPIC_URL, headers, body)
        stop = data.get("stop_reason")
        if stop == "refusal":
            raise self._declined()
        if stop == "max_tokens":
            raise self._cut_off()
        if stop == "schema_enforcement_failed":
            return ""  # not usable; the engine asks once more
        return "".join(b.get("text") or "" for b in data.get("content") or []
                       if isinstance(b, dict) and b.get("type") == "text")

    # ------------------------------------------------------------------ OpenAI and compatible servers
    def _call_openai(self, cfg, system, prompt, schema):
        body = {"model": cfg["model"], "messages": self._messages(system, prompt)}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "odoo_report", "strict": True, "schema": schema}}
        return self._openai_text(self._post(cfg, OPENAI_URL, {"Authorization": "Bearer " + cfg["api_key"]}, body))

    def _call_openai_compatible(self, cfg, system, prompt, schema):
        body = {"model": cfg["model"], "messages": self._messages(system + self._schema_text(schema), prompt)}
        if schema:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": "Bearer " + cfg["api_key"]} if cfg["api_key"] else {}
        return self._openai_text(self._post(cfg, cfg["base_url"] + "/chat/completions", headers, body))

    @staticmethod
    def _messages(system, prompt):
        return [{"role": "system", "content": system}, {"role": "user", "content": prompt}]

    @staticmethod
    def _schema_text(schema):
        return "\n\nAnswer with one JSON object that follows this JSON schema:\n" + json.dumps(schema) if schema else ""

    def _openai_text(self, data):
        choices = data.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, dict):
            raise ProviderError(self.env._("The AI service sent an empty answer."))
        message = choice.get("message") or {}
        if message.get("refusal") or choice.get("finish_reason") == "content_filter":
            raise self._declined()
        if choice.get("finish_reason") == "length":
            raise self._cut_off()
        content = message.get("content")
        return content if isinstance(content, str) else ""

    # ------------------------------------------------------------------ Gemini
    def _call_gemini(self, cfg, system, prompt, schema):
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        }
        if schema:
            body["generationConfig"] = {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}}
        data = self._post(cfg, GEMINI_URL % cfg["model"], {"x-goog-api-key": cfg["api_key"]}, body)
        candidates = data.get("candidates")
        candidate = candidates[0] if isinstance(candidates, list) and candidates else None
        if not isinstance(candidate, dict):
            raise self._declined()
        if candidate.get("finishReason") == "MAX_TOKENS":
            raise self._cut_off()
        parts = (candidate.get("content") or {}).get("parts") or []
        return "".join(p.get("text") or "" for p in parts if isinstance(p, dict) and not p.get("thought"))


class AskDataRequest(models.Model):
    """One line per request sent to the AI, to enforce the limits. Never the question or the answer."""
    _name = "ask.data.request"
    _description = "Ask Your Data: AI request"
    _order = "id desc"
    _rec_name = "ai_model"

    user_id = fields.Many2one("res.users", string="User", required=True, readonly=True, index=True, ondelete="cascade")
    provider = fields.Selection(PROVIDERS, readonly=True)
    ai_model = fields.Char("AI Model", readonly=True)
    status = fields.Selection([("ok", "Answered"), ("failed", "Failed")], default="failed", required=True, readonly=True)

    @api.model
    def _limits(self):
        def number(key, default):
            try:
                return max(0, int(get_param(self.env, key, str(default))))
            except ValueError:
                return default
        return number("daily_limit", 100), number("user_daily_limit", 25)

    @api.model
    def _check_limits(self):
        """Stop when the database or the user reached the administrator's limit for 24 hours."""
        total, per_user = self._limits()
        since = fields.Datetime.subtract(fields.Datetime.now(), hours=24)
        log = self.sudo()
        if log.search_count([("create_date", ">=", since)]) >= total:
            raise UserError(self.env._(
                "The limit of %s AI requests in 24 hours for this database is reached. Saved reports still work, "
                "because they do not use AI. An administrator can change the limit in the settings.", total))
        if log.search_count([("create_date", ">=", since), ("user_id", "=", self.env.uid)]) >= per_user:
            raise UserError(self.env._(
                "You reached your limit of %s AI requests in 24 hours. Saved reports still work, because they do "
                "not use AI. An administrator can change the limit in the settings.", per_user))

    @api.model
    def _start(self):
        cfg = self.env["ask.data.provider"]._config()
        return self.sudo().create({
            "user_id": self.env.uid, "provider": cfg["provider"] or False, "ai_model": cfg["model"]})

    @api.autovacuum
    def _gc_old(self):
        limit = fields.Datetime.subtract(fields.Datetime.now(), days=180)
        self.sudo().search([("create_date", "<", limit)], limit=5000).unlink()
