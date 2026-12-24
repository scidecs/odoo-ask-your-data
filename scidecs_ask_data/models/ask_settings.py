# -*- coding: utf-8 -*-
import re

from odoo import api, fields, models
from odoo.exceptions import UserError

from . import compat
from .ask_engine import MAX_ROWS
from .ask_provider import DEFAULT_MODELS, MODEL_NAME_RE, PROVIDERS, ProviderError, get_param, set_param


class AskDataSettings(models.TransientModel):
    """Settings screen. Values live in system parameters, readable by administrators only."""
    _name = "ask.data.settings"
    _description = "Ask Your Data: settings"

    provider = fields.Selection(PROVIDERS, string="AI Provider", default=lambda s: get_param(s.env, "provider") or "gemini", required=True)
    # Only a way in: no column in this table, and a saved key is never sent back to the screen.
    api_key = fields.Char("API Key", compute="_compute_api_key", inverse="_inverse_api_key")
    key_saved = fields.Boolean(compute="_compute_provider_info")
    remove_key = fields.Boolean("Remove the Saved Key")
    ai_model = fields.Char("AI Model", compute="_compute_ai_model", store=True, readonly=False,
                           help="Leave empty to use the default shown. Any model name of the provider can be entered.")
    default_model = fields.Char(compute="_compute_provider_info")
    base_url = fields.Char("Server Address", default=lambda s: get_param(s.env, "base_url"))
    daily_limit = fields.Integer("AI Requests in 24 Hours, All Users", default=lambda s: s.env["ask.data.request"]._limits()[0])
    user_daily_limit = fields.Integer("AI Requests in 24 Hours, per User", default=lambda s: s.env["ask.data.request"]._limits()[1])
    max_rows = fields.Integer("Rows Shown at Most", default=lambda s: s.env["ask.data.engine"]._max_rows())
    model_count = fields.Integer(compute="_compute_models")
    missing_models = fields.Char(compute="_compute_models")
    test_ok = fields.Char(readonly=True)
    test_error = fields.Char(readonly=True)

    @api.depends("provider")
    def _compute_provider_info(self):
        for rec in self:
            rec.key_saved = bool(get_param(rec.env, "api_key.%s" % rec.provider))
            rec.default_model = DEFAULT_MODELS.get(rec.provider) or False

    @api.depends("provider")
    def _compute_ai_model(self):
        for rec in self:
            rec.ai_model = get_param(rec.env, "model.%s" % rec.provider) or False

    def _compute_api_key(self):
        self.api_key = False

    def _inverse_api_key(self):
        for rec in self:
            key = (rec.api_key or "").strip()
            if not key:
                continue
            if re.search(r"\s", key):
                raise UserError(rec.env._("The API key must not contain spaces."))
            set_param(rec.env, "api_key.%s" % rec.provider, key)
            if rec.provider == "openai_compatible":
                set_param(rec.env, "api_key_url", rec._clean_url())

    def _clean_url(self):
        return (self.base_url or "").strip().rstrip("/")

    def _compute_models(self):
        Models = self.env["ask.data.model"]
        labels = [self.env["ir.model"]._get(name).name for name, _hint in Models._missing_suggestions()]
        for rec in self:
            rec.model_count = Models.search_count([])
            rec.missing_models = ", ".join(labels) or False

    def _store_values(self):
        self.ensure_one()
        _ = compat.translator(self.env)
        url, name = self._clean_url(), (self.ai_model or "").strip()
        if self.provider == "openai_compatible" and not re.match(r"^https?://[^\s/@]+(/\S*)?$", url):
            raise UserError(_("Enter the server address, for example http://localhost:11434/v1"))
        if name and not MODEL_NAME_RE.match(name):
            raise UserError(_("The name of the AI model may only contain letters, digits and . _ : / @ -"))
        if self.provider == "openai_compatible" and not name:
            raise UserError(_("Enter the name of the AI model your server runs."))
        if self.daily_limit < 0 or self.user_daily_limit < 0:
            raise UserError(_("The limits cannot be negative. Use 0 to stop all AI requests."))
        if not 1 <= self.max_rows <= MAX_ROWS:
            raise UserError(_("The number of rows must be between 1 and %s.", MAX_ROWS))
        set_param(self.env, "provider", self.provider)
        set_param(self.env, "model.%s" % self.provider, name)
        set_param(self.env, "base_url", url)
        if self.remove_key:
            set_param(self.env, "api_key.%s" % self.provider, "")
        for name in ("daily_limit", "user_daily_limit", "max_rows"):
            set_param(self.env, name, str(self[name]))
        self.remove_key = False

    def action_save(self):
        self._store_values()
        return {"type": "ir.actions.act_window_close"}

    def action_test(self):
        self._store_values()
        self.write({"test_ok": False, "test_error": False})
        try:
            answer = self.env["ask.data.provider"]._complete(
                "You are a connection test. Reply with the single word OK.", "Reply OK.")
            self.test_ok = self.env._("Connected. The model answered: %s", " ".join(answer.split())[:60] or "-")
        except ProviderError as err:
            self.test_error = str(err)
        self.invalidate_recordset()
        return self._reopen()

    def action_add_models(self):
        self.env["ask.data.model"]._add_suggested()
        self.invalidate_recordset(["model_count", "missing_models"])
        return self._reopen()

    def _reopen(self):
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id, "view_mode": "form",
                "views": [(False, "form")], "target": "new", "name": self.env._("Settings")}
