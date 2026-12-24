# -*- coding: utf-8 -*-
from datetime import date, datetime
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from ..models.ask_engine import DefinitionError
from ..models.ask_model import SUGGESTED, is_blocked
from ..models import compat
from .common import AskDataCase, definition, where


@tagged("post_install", "-at_install")
class TestEngine(AskDataCase):

    def setUp(self):
        super().setUp()
        self.engine = self.env["ask.data.engine"].with_user(self.user)

    def rows(self, **parts):
        parts.setdefault("filters", []).append(self.mine)
        plan, result, error = self.engine._report(definition(**parts))
        self.assertFalse(error)
        return [[cell["text"] for cell in row] for row in result["rows"]], result, plan

    def refused(self, **parts):
        with self.assertRaises(DefinitionError) as caught:
            self.engine._plan(definition(**parts))
        return str(caught.exception)

    # ---------------------------------------------------------------- figures
    def test_group_and_total(self):
        rows, result, plan = self.rows()
        self.assertEqual(rows, [["India", "2"], ["United Arab Emirates", "1"], ["Not set", "1"]]
                         if rows[1][0] != "Not set" else [["India", "2"], ["Not set", "1"], ["United Arab Emirates", "1"]])
        self.assertEqual(result["totals"][0]["text"], "4")
        self.assertEqual(result["count"], 4)
        self.assertIn(("Looks at", plan["label"]), plan["words"])

    def test_limit_and_more(self):
        rows, result, _plan = self.rows(limit=1)
        self.assertEqual(rows, [["India", "2"]])
        self.assertTrue(result["more"])
        self.assertEqual(result["totals"][0]["text"], "4", "The total covers all records")

    def test_single_figure(self):
        rows, _result, _plan = self.rows(group_by=[])
        self.assertEqual(rows, [["4"]])

    def test_plain_list_and_order(self):
        rows, _result, _plan = self.rows(group_by=[], measures=[], columns=["name", "country_id", "employee"],
                                         order=[{"field": "name", "direction": "desc"}], limit=2)
        self.assertEqual([row[0] for row in rows], ["ZZAsk Gamma", "ZZAsk Delta"])
        self.assertEqual(rows[0][1:], ["United Arab Emirates", "No"])

    def test_any_filter_matches_one(self):
        plan = self.engine._plan(definition(match="any", filters=[
            where("name", "equals", "zzask alpha"), where("name", "equals", "ZZAsk Beta", "ZZAsk Gamma")]))
        self.assertEqual(self.env["res.partner"].search_count(plan["domain"]), 3)

    def test_filters(self):
        for expected, leaf in [
            (2, where("country_id", "equals", "india")), (1, where("country_id", "is_not_set")),
            (3, where("country_id", "is_set")), (1, where("employee", "equals", "true")),
            (3, where("employee", "not_equals", "true")), (1, where("city", "contains", "mumb")),
            (3, where("country_id", "contains", "ind", "emirates")), (4, where("create_date", "in_period", "today")),
            (0, where("create_date", "less", "today")), (4, where("create_date", "greater", "today-1")),
            (0, where("city", "contains", "%")), (0, where("name", "contains", "_")),
            (4, where("create_date", "in_period", "last_7_days")), (0, where("create_date", "in_period", "2019-Q3")),
        ]:
            _rows, result, _plan = self.rows(filters=[leaf])
            self.assertEqual(result["count"], expected, leaf)

    def test_date_groups_and_empty(self):
        rows, _result, _plan = self.rows(group_by=[{"field": "create_date", "interval": "month"}], chart="line")
        self.assertEqual(len(rows), 1)
        rows, result, _plan = self.rows(filters=[where("name", "equals", "nobody at all")])
        self.assertEqual((rows, result["count"]), ([], 0))

    def test_periods(self):
        engine = self.engine
        with patch.object(type(engine), "_today", return_value=date(2026, 2, 10)):
            for value, first, last in [
                ("last_quarter", date(2025, 10, 1), date(2025, 12, 31)), ("this_month", date(2026, 2, 1), date(2026, 2, 28)),
                ("last_month", date(2026, 1, 1), date(2026, 1, 31)), ("next_month", date(2026, 3, 1), date(2026, 3, 31)),
                ("last_year", date(2025, 1, 1), date(2025, 12, 31)), ("last_30_days", date(2026, 1, 12), date(2026, 2, 10)),
                ("next_7_days", date(2026, 2, 10), date(2026, 2, 16)), ("2026-Q3", date(2026, 7, 1), date(2026, 9, 30)),
                ("2024-02", date(2024, 2, 1), date(2024, 2, 29)), ("2026", date(2026, 1, 1), date(2026, 12, 31)),
                ("today-90", date(2025, 11, 12), date(2025, 11, 12)),
            ]:
                self.assertEqual(engine._period(value, "f"), (first, last), value)
            for value in ("soon", "2026-13", "2026-02-30", "last_0_days", "last_9999_years", "1 or 1=1", ""):
                with self.assertRaises(DefinitionError, msg=value):
                    engine._period(value, "f")

    def test_period_uses_the_users_time_zone(self):
        engine = self.engine.with_context(tz="Asia/Kolkata")
        domain, _words = engine._leaf("res.partner", where("create_date", "in_period", "2026-09-15"), engine._enabled())
        self.assertEqual([leaf[2] for leaf in domain if isinstance(leaf, tuple)], ["2026-09-14 18:30:00", "2026-09-15 18:30:00"])

    # ---------------------------------------------------------------- what is refused
    def test_only_enabled_models(self):
        for model in ("res.users", "ir.config_parameter", "ir.attachment", "ask.data.question", "res.country", "no.such.model", ""):
            self.refused(model=model)
        self.partner_config.active = False
        self.refused()

    def test_blocked_models_cannot_be_enabled(self):
        for name in ("res.users", "ir.config_parameter", "mail.message", "ask.data.request", "ir.attachment", "bus.bus", "res.groups"):
            self.assertTrue(is_blocked(self.env, name), name)
            with self.assertRaises(ValidationError):
                self.env["ask.data.model"].create({"model_id": self.env["ir.model"]._get_id(name)})
        self.assertFalse(is_blocked(self.env, "res.partner"))
        for name, _hint in SUGGESTED:
            self.assertTrue(name not in self.env or not is_blocked(self.env, name), name)

    def test_fields_and_paths(self):
        self.refused(filters=[where("no_such_field", "equals", "x")])
        self.refused(filters=[where("country_id.code", "equals", "IN")])  # countries are not enabled
        self.refused(filters=[where("user_ids.password", "contains", "a")])
        self.refused(filters=[where("parent_id.parent_id.name", "contains", "a")])
        self.refused(filters=[where("signup_token", "contains", "a")])
        self.refused(group_by=[{"field": "comment", "interval": "none"}])
        self.refused(measures=[{"field": "name", "aggregate": "sum"}])
        self.refused(measures=[{"field": "country_id", "aggregate": "array_agg"}])
        self.refused(measures=[], group_by=[], columns=[])
        self.refused(measures=[], group_by=[], columns=["image_1920"])
        plan = self.engine._plan(definition(filters=[where("parent_id.city", "equals", "Pune")]))
        self.assertEqual(plan["domain"], [("parent_id.city", "=ilike", "Pune")])

    def test_operators_and_values(self):
        self.refused(filters=[where("name", "=", "x")])
        self.refused(filters=[where("name", "child_of", "1")])
        self.refused(filters=[where("name", "greater", "x")])
        self.refused(filters=[where("name", "equals")])
        self.refused(filters=[where("name", "equals", " ")])
        self.refused(filters=[where("name", "in_period", "today")])
        self.refused(filters=[where("employee", "equals", "maybe")])
        self.refused(filters=[where("type", "equals", "no such option")])
        self.refused(filters=[where("create_date", "contains", "2026")])
        self.refused(filters=[where("color", "equals", "nan")])
        self.refused(filters=[where("color", "equals", "1) OR 1=1")])
        self.refused(filters=[self.mine] * 13)
        self.refused(filters=[{"field": "name", "operator": "equals", "values": [{"a": 1}]}])
        self.refused(filters="name = 1")
        self.refused(group_by=["country_id"])

    def test_sql_in_every_place_stays_text(self):
        attack = "x'; DROP TABLE res_partner; --"
        _rows, result, _plan = self.rows(filters=[where("name", "equals", attack)])
        self.assertEqual(result["count"], 0)
        for parts in ({"model": attack}, {"group_by": [{"field": attack, "interval": "none"}]},
                      {"measures": [{"field": attack, "aggregate": "sum"}]},
                      {"measures": [], "group_by": [], "columns": [attack]}, {"filters": [where(attack, "equals", "x")]}):
            self.refused(**parts)
        plan = self.engine._plan(definition(order=[{"field": attack, "direction": attack}],
                                            group_by=[{"field": "country_id", "interval": attack}], limit=10 ** 9, chart=attack))
        self.assertEqual(plan["order"], [("__count", "desc")])
        self.assertEqual(plan["groups"][0]["spec"], "country_id")
        self.assertLessEqual(plan["limit"], 1000)
        self.assertEqual(plan["chart"], "none")

    # ---------------------------------------------------------------- rights
    def test_hidden_and_restricted_fields(self):
        field = self.env["ir.model.fields"]._get("res.partner", "city")
        self.partner_config.excluded_field_ids = field
        self.refused(filters=[where("city", "equals", "Pune")])
        self.assertNotIn("\ncity (", self.engine._catalogue(self.engine._enabled()))
        with patch.object(self.env["res.partner"]._fields["ref"], "groups", "base.group_system"):
            if hasattr(self.engine.env, "_field_access_memo"):  # Odoo 20 remembers earlier checks
                self.engine.env._field_access_memo.clear()
            self.refused(filters=[self.mine])
            self.assertTrue(self.env["ask.data.engine"].with_user(self.env.ref("base.user_admin"))._plan(
                definition(filters=[self.mine])))

    def test_model_without_read_right(self):
        # Mail servers and the like are blocked by name; here an ordinary model the user may not read.
        config = self.env["ask.data.model"].create({"model_id": self.env["ir.model"]._get_id("res.country")})
        self.assertIn("res.country", self.engine._enabled())
        original = compat.can_read
        with patch.object(compat, "can_read", lambda env, model: model != "res.country" and original(env, model)):
            self.assertNotIn("res.country", self.engine._enabled())
            self.refused(model="res.country", group_by=[])
        self.assertTrue(config)

    def test_catalogue_holds_names_only(self):
        text = self.engine._catalogue(self.engine._enabled())
        self.assertIn("country_id (Country, many2one -> res.country)", text)
        for value in ("ZZAsk", "ASKTEST", "Pune", "India", self.env.company.name, self.user.login):
            self.assertNotIn(value, text)
        for secret in ("signup", "token", "password"):
            self.assertNotIn(secret, text.lower())

    def test_reading_changes_nothing(self):
        before = self.partners.mapped("write_date")
        self.rows()
        self.partners.invalidate_recordset()
        self.assertEqual(before, self.partners.mapped("write_date"))
        self.assertTrue(all(isinstance(d, datetime) for d in before))
