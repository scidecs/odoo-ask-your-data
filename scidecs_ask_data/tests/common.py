# -*- coding: utf-8 -*-
import json
from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user

from ..models.ask_provider import set_param

FAKE_KEY = "fake-key-for-tests"


def definition(**parts):
    """A valid definition on contacts; ``parts`` replaces what a test is about."""
    base = {
        "answerable": True, "reason": "", "title": "Contacts by country", "model": "res.partner", "match": "all",
        "filters": [], "group_by": [{"field": "country_id", "interval": "none"}],
        "measures": [{"field": "__count", "aggregate": "count"}], "columns": [], "order": [], "limit": 0, "chart": "bar"}
    base.update(parts)
    return base


def where(field, operator, *values):
    return {"field": field, "operator": operator, "values": list(values)}


class AskDataCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, "ask_user", groups="base.group_user,scidecs_ask_data.group_ask_data_user")
        cls.other = new_test_user(cls.env, "ask_other", groups="base.group_user,scidecs_ask_data.group_ask_data_user")
        cls.partner_config = cls.env["ask.data.model"].search([("model", "=", "res.partner")])
        set_param(cls.env, "provider", "gemini")
        set_param(cls.env, "api_key.gemini", FAKE_KEY)
        cls.india, cls.uae = cls.env.ref("base.in"), cls.env.ref("base.ae")
        cls.partners = cls.env["res.partner"].create([
            {"name": "ZZAsk Alpha", "ref": "ASKTEST", "country_id": cls.india.id, "city": "Pune"},
            {"name": "ZZAsk Beta", "ref": "ASKTEST", "country_id": cls.india.id, "city": "Mumbai", "is_company": True},
            {"name": "ZZAsk Gamma", "ref": "ASKTEST", "country_id": cls.uae.id, "city": "Dubai"},
            {"name": "ZZAsk Delta", "ref": "ASKTEST"},
        ])
        cls.mine = where("ref", "equals", "ASKTEST")

    def fake_ai(self, *answers):
        """Replace the AI: each request gets the next answer (dict, text or exception)."""
        queue = [json.dumps(a) if isinstance(a, dict) else a for a in answers]
        self.sent = []

        def complete(_self, system, prompt, schema=None):
            self.sent.append((system, prompt))
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        patcher = patch.object(type(self.env["ask.data.provider"]), "_complete", complete)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, text="contacts by country", user=None):
        question = self.env["ask.data.question"].with_user(user or self.user).create({"question": text})
        question.action_ask()
        return question
