# -*- coding: utf-8 -*-
import json
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

from . import ask_render, compat
from .ask_engine import MAX_QUESTION, DefinitionError, load_definition

KEEP_UNSAVED_DAYS = 90


def _definition(model, title, **parts):
    return dict({"title": title, "model": model, "match": "all", "filters": [], "group_by": [], "measures": [],
                 "columns": [], "order": [], "limit": 0, "chart": "bar"}, **parts)


def _where(field, operator, *values):
    return {"field": field, "operator": operator, "values": list(values)}


def _by(field, interval="none"):
    return {"field": field, "interval": interval}


def _sum(field):
    return {"field": field, "aggregate": "sum"}


# Ready-made reports: written here, so they work before an AI provider is connected.
EXAMPLES = {
    "sales": ("Sales by salesperson last quarter", _definition(
        "sale.report", "Sales by salesperson last quarter",
        filters=[_where("state", "equals", "sale"), _where("date", "in_period", "last_quarter")],
        group_by=[_by("user_id")], measures=[_sum("price_subtotal")])),
    "sales_month": ("Sales per month this year", _definition(
        "sale.report", "Sales per month this year",
        filters=[_where("state", "equals", "sale"), _where("date", "in_period", "this_year")],
        group_by=[_by("date", "month")], measures=[_sum("price_subtotal")], chart="line")),
    "invoices": ("Overdue customer invoices", _definition(
        "account.move", "Overdue customer invoices",
        filters=[_where("move_type", "equals", "out_invoice"), _where("state", "equals", "posted"),
                 _where("payment_state", "equals", "not_paid", "partial"), _where("invoice_date_due", "less", "today")],
        columns=["name", "partner_id", "invoice_date_due", "amount_total_signed", "amount_residual_signed"],
        order=[{"field": "invoice_date_due", "direction": "asc"}], chart="none")),
    "leads": ("Open opportunities by stage", _definition(
        "crm.lead", "Open opportunities by stage",
        filters=[_where("type", "equals", "opportunity")],
        group_by=[_by("stage_id")], measures=[{"field": "__count", "aggregate": "count"}, _sum("expected_revenue")])),
    "contacts": ("Contacts by country", _definition(
        "res.partner", "Contacts by country",
        group_by=[_by("country_id")], measures=[{"field": "__count", "aggregate": "count"}])),
    "new_contacts": ("New contacts per month in the last 12 months", _definition(
        "res.partner", "New contacts per month",
        filters=[_where("create_date", "in_period", "last_12_months")],
        group_by=[_by("create_date", "month")], measures=[{"field": "__count", "aggregate": "count"}], chart="line")),
}


class AskDataQuestion(models.Model):
    _name = "ask.data.question"
    _description = "Ask Your Data: question and report"
    _order = "id desc"

    name = fields.Char("Title")
    question = fields.Text("Your Question", help="Ask in your own words, in any language the AI model understands.")
    state = fields.Selection(
        [("draft", "New"), ("done", "Report"), ("error", "Not Answered")], string="Status", default="draft", required=True, readonly=True, copy=True)
    error = fields.Char("Reason", readonly=True)
    definition = fields.Text(
        readonly=True, help="What the AI returned, checked by Odoo. It is checked again every time the report is opened.")
    from_ai = fields.Boolean("Made with AI", readonly=True)
    saved = fields.Boolean("Saved", copy=False)
    shared = fields.Boolean(
        "Shared", copy=False, help="Colleagues who use Ask Your Data can open this report. Each of them sees only the "
                                   "records their own access rights allow.")
    user_id = fields.Many2one(
        "res.users", string="Asked By", default=lambda self: self.env.user, required=True, readonly=True, copy=False,
        index=True, ondelete="cascade")
    company_id = fields.Many2one(
        "res.company", string="Company", default=lambda self: self.env.company, required=True, readonly=True, copy=False, index=True)

    # Never stored: worked out for whoever opens the report, with that person's rights.
    explanation = fields.Html(compute="_compute_report", sanitize=False, string="How Odoo Understood It")
    result = fields.Html(compute="_compute_report", sanitize=False)
    can_open_records = fields.Boolean(compute="_compute_report")
    is_owner = fields.Boolean(compute="_compute_is_owner")
    sent_to = fields.Char(compute="_compute_help")
    examples = fields.Char(compute="_compute_help")

    # ------------------------------------------------------------------ screen
    @api.depends("user_id")
    @api.depends_context("uid")
    def _compute_is_owner(self):
        for rec in self:
            rec.is_owner = rec.user_id == self.env.user

    @api.depends("state")
    @api.depends_context("uid", "allowed_company_ids")
    def _compute_help(self):
        sent_to = self.env["ask.data.provider"]._provider_label()
        examples = ",".join(self._usable_examples()) if any(rec.state != "done" for rec in self) else ""
        for rec in self:
            rec.sent_to = sent_to
            rec.examples = examples

    @api.model
    def _usable_examples(self):
        """Ready-made reports this user can run on the installed and enabled models."""
        engine = self.env["ask.data.engine"]
        enabled = engine._enabled()
        found = []
        for key, (_question, definition) in EXAMPLES.items():
            try:
                engine._plan(definition, enabled)
            except DefinitionError:
                continue
            found.append(key)
        return found

    @api.depends("definition", "state")
    @api.depends_context("uid", "allowed_company_ids", "lang", "tz")
    def _compute_report(self):
        engine = self.env["ask.data.engine"]
        for rec in self:
            rec.explanation = rec.result = False
            rec.can_open_records = False
            if rec.state != "done" or not rec.definition:
                continue
            plan, result, error = engine._report(load_definition(rec.definition))
            if plan:
                rec.explanation = self._explanation_html(plan)
            if error:
                rec.result = Markup("<div class='alert alert-warning' role='alert'>%s</div>") % error
            else:
                rec.result = self._result_html(plan, result)
                rec.can_open_records = bool(result["count"])

    def _explanation_html(self, plan):
        rows = Markup("").join(
            Markup("<tr><td class='text-muted pe-4 py-1 text-nowrap'>%s</td><td class='py-1'>%s</td></tr>") % pair for pair in plan["words"])
        return Markup("<table class='table table-sm table-borderless w-auto mb-0'><tbody>%s</tbody></table>") % rows

    def _result_html(self, plan, result):
        _ = compat.translator(self.env)
        if not result["count"]:
            return Markup("<div class='alert alert-info' role='status'><b>%s</b> %s</div>") % (
                _("No records match."), _("Check the filters above: a period or a name may be different in Odoo."))
        groups, measures = plan["groups"], plan["measures"]
        parts, notes = [], list(plan["notes"])
        if measures and not groups:
            parts.append(ask_render.cards([(m["label"], c["text"]) for m, c in zip(measures, result["rows"][0])]))
        else:
            if groups:
                svg, shown, cut = self._chart(plan, result)
                if svg:
                    parts.append(Markup("<div class='mb-4'><div class='text-muted mb-2'>%s</div>%s</div>") % (measures[0]["label"], svg))
                    if cut:
                        notes.append(_("The chart shows the first %s rows.", shown))
            columns = groups + measures if groups else plan["columns"]
            numeric = [i for i, c in enumerate(columns) if i >= len(groups) and c["type"] in ("integer", "float", "monetary")]
            parts.append(ask_render.table(
                [c["label"] for c in columns], result["rows"], result["totals"],
                _("Total of all records") if result["more"] else _("Total"), numeric))
        if result["more"] and not plan["asked_limit"]:
            notes.append(_("Only the first %s rows are shown. The total covers all records.", plan["limit"])
                         if result["totals"] else _("Only the first %s rows are shown.", plan["limit"]))
        elif result["more"] and result["totals"]:
            notes.append(_("The total covers all records, not only the rows shown."))
        if result["mixed"]:
            parts.insert(0, Markup("<div class='alert alert-warning' role='alert'>%s</div>") % _(
                "%s: the records are in more than one currency and were added up without converting them. "
                "Add a filter on the currency, or ask for an amount in company currency.", ", ".join(result["mixed"])))
        notes.append(_("Worked out from %s records you may see, just now.", result["count"]))
        parts.append(Markup("<div class='text-muted small'>%s</div>") % Markup("<br/>").join(notes))
        return Markup("").join(parts)

    def _chart(self, plan, result):
        groups, measures = plan["groups"], plan["measures"]
        rows, first = result["rows"], groups[0]
        is_time = bool(first["interval"]) and len(groups) == 1
        at = len(groups)
        if is_time:
            rows = sorted((r for r in rows if r[0]["value"]), key=lambda r: r[0]["value"])
            points = [(r[0]["text"], r[at]["value"], r[at]["text"]) for r in rows]
            if not result["more"] and measures[0]["aggregate"] in ("sum", "count") and rows:
                points = self._fill_gaps(first["interval"], rows, points)
        else:
            points = [(" / ".join(c["text"] for c in r[:at]), r[at]["value"], r[at]["text"]) for r in rows]
        kind = plan["chart"]
        if kind == "line" and not is_time:
            kind = "bar"
        svg, shown = ask_render.chart(kind, points, plan["title"] or measures[0]["label"], is_time)
        return svg, shown, 0 < shown < len(points)

    def _fill_gaps(self, interval, rows, points):
        """Show periods without records as zero, so a line does not jump over them."""
        step = {"day": timedelta(days=1), "week": timedelta(days=7), "month": relativedelta(months=1),
                "quarter": relativedelta(months=3), "year": relativedelta(years=1)}[interval]
        known = {r[0]["value"]: p for r, p in zip(rows, points)}
        day, last, filled = rows[0][0]["value"], rows[-1][0]["value"], []
        engine = self.env["ask.data.engine"]
        while day <= last:
            filled.append(known.get(day) or (engine._interval_text(day, interval), 0, "0"))
            if len(filled) > ask_render.MAX_POINTS:
                return points
            day += step
        return filled

    # ------------------------------------------------------------------ ownership
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                vals["user_id"] = self.env.uid
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and "user_id" in vals:
            raise UserError(self.env._("A question always belongs to the person who asked it."))
        return super().write(vals)

    # ------------------------------------------------------------------ buttons
    def _check_owner(self):
        self.ensure_one()
        if self.user_id != self.env.user:
            raise UserError(self.env._("Only %s can change this report. Copy it to your own reports first.", self.user_id.name))

    def action_ask(self):
        self._check_owner()
        question = (self.question or "").strip()
        if not question:
            raise UserError(self.env._("Type a question first, for example: sales by salesperson last quarter."))
        if len(question) > MAX_QUESTION:
            raise UserError(self.env._("Keep the question under %s characters.", MAX_QUESTION))
        definition, error = self.env["ask.data.engine"]._interpret(question)
        if error:
            # Kept on the record instead of raised, so the request stays counted in the daily limit.
            self.write({"state": "error", "error": error, "definition": False, "name": question.split("\n")[0][:120]})
        else:
            self._store(definition, question, True)
        return True

    def _store(self, definition, question, from_ai):
        self.write({
            "state": "done", "error": False, "question": question, "from_ai": from_ai,
            "definition": json.dumps(definition, indent=2, ensure_ascii=False),
            "name": definition.get("title") or question.split("\n")[0][:120]})

    def action_example(self):
        self._check_owner()
        found = EXAMPLES.get(self.env.context.get("ask_example"))
        if not found:
            raise UserError(self.env._("This ready-made report does not exist."))
        self._store(found[1], found[0], False)
        return True

    def action_edit(self):
        """Back to the question, to change it and ask again."""
        self._check_owner()
        self.write({"state": "draft", "error": False})
        return True

    def action_refresh(self):
        """The report is worked out every time it is shown; reloading the screen is enough."""
        self.ensure_one()
        return True

    def action_save_report(self):
        self._check_owner()
        self.saved = True
        return True

    def action_unsave(self):
        self._check_owner()
        self.write({"saved": False, "shared": False})
        return True

    def action_share(self):
        self._check_owner()
        self.write({"saved": True, "shared": True})
        return True

    def action_unshare(self):
        self._check_owner()
        self.shared = False
        return True

    def action_copy_to_mine(self):
        self.ensure_one()
        mine = self.copy({"saved": True})
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": mine.id, "view_mode": "form",
                "views": [(False, "form")], "target": "current"}

    def action_open_records(self):
        """The records behind the figures, in Odoo's own list with the same filter and groups."""
        self.ensure_one()
        try:
            plan = self.env["ask.data.engine"]._plan(load_definition(self.definition))
        except DefinitionError as err:
            raise UserError(self.env._("This report cannot be shown to you: %s", err))
        return {
            "type": "ir.actions.act_window", "name": self.name or plan["label"], "res_model": plan["model"],
            "view_mode": "list,form", "views": [(False, "list"), (False, "form")], "target": "current",
            "domain": plan["domain"],
            "context": {"group_by": [g["spec"] for g in plan["groups"]], "create": False},
        }

    # ------------------------------------------------------------------ upkeep
    @api.autovacuum
    def _gc_unsaved(self):
        limit = fields.Datetime.subtract(fields.Datetime.now(), days=KEEP_UNSAVED_DAYS)
        self.sudo().search([("saved", "=", False), ("write_date", "<", limit)], limit=5000).unlink()
