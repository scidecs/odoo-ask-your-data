# -*- coding: utf-8 -*-
"""The list of Odoo models questions may be about. Nothing outside this list is ever read."""
import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from . import compat

# Technical and secret-bearing models: never available, whatever the administrator adds.
BLOCKED_MODEL_RE = re.compile(
    r"^(ir|base|bus|mail|discuss|auth|web|iap|fetchmail|sms|digest|certificate|api|google|microsoft|privacy|ask\.data|"
    r"res\.users|res\.groups|res\.config|res\.partner\.bank|res\.lang|change\.password|payment\.(token|provider|method)|"
    r"website\.(visitor|track)|onboarding|cloud_storage|account\.(online|edi\.proxy).*)([._]|$)")

# (model, hint for the AI). Reports first: they are made for questions.
SUGGESTED = [
    ("sale.report", "Best source for sales order totals by customer, product, category, salesperson, team or period. Confirmed orders have state 'sale'."),
    ("account.invoice.report", "Best source for invoiced amounts by customer, product, category or period. Customer invoices have move_type out_invoice and out_refund, vendor bills in_invoice and in_refund. Posted invoices have state 'posted'."),
    ("purchase.report", "Best source for purchase totals by vendor, product, category, buyer or period."),
    ("sale.order", "Quotations and sales orders. Confirmed orders have state 'sale'."),
    ("sale.order.line", "Lines of quotations and sales orders."),
    ("purchase.order", "Requests for quotation and purchase orders."),
    ("account.move", "Invoices, bills, credit notes and journal entries; use for unpaid or overdue invoices (amount_residual_signed, invoice_date_due, payment_state). Always filter move_type and state 'posted'."),
    ("account.payment", "Customer and vendor payments."),
    ("crm.lead", "Leads and opportunities."),
    ("res.partner", "Contacts: customers, vendors and their addresses."),
    ("product.template", "Products."),
    ("product.product", "Product variants."),
    ("stock.quant", "Quantity on hand by product and location. Own stock is in locations with usage 'internal'."),
    ("stock.location", "Stock locations."),
    ("stock.picking", "Receipts, deliveries and internal transfers."),
    ("mrp.production", "Manufacturing orders."),
    ("project.project", "Projects."),
    ("project.task", "Project tasks."),
    ("helpdesk.ticket", "Helpdesk tickets."),
    ("pos.order", "Point of sale orders."),
    ("report.pos.order", "Best source for point of sale totals by product, cashier or period."),
]


def is_blocked(env, name):
    """True for models that can never be asked about."""
    if not name or name not in env or BLOCKED_MODEL_RE.match(name):
        return True
    Model = env[name]
    return bool(Model._abstract or Model._transient)


class AskDataModel(models.Model):
    _name = "ask.data.model"
    _description = "Ask Your Data: model questions may be about"
    _order = "sequence, id"
    _rec_name = "model"

    sequence = fields.Integer(default=100)
    active = fields.Boolean(default=True, help="Switch off to stop questions about this model without losing the set-up.")
    model_id = fields.Many2one(
        "ir.model", string="Odoo Model", required=True, ondelete="cascade",
        domain=[("transient", "=", False), ("abstract", "=", False)] if compat.ODOO_MAJOR >= 19 else [("transient", "=", False)])
    model = fields.Char(related="model_id.model", store=True, string="Technical Name", readonly=True)
    hint = fields.Char(
        "Hint for the AI",
        help="Optional. Tells the AI when to use this model and what its values mean. It is sent to the AI provider, "
             "so do not write confidential information here.")
    excluded_field_ids = fields.Many2many(
        "ir.model.fields", "ask_data_model_field_rel", "ask_model_id", "field_id", string="Hidden Fields",
        domain="[('model_id', '=', model_id)]",
        help="These fields are never sent to the AI and cannot be used in a question, a saved report or a filter.")
    excluded_names = fields.Char(compute="_compute_excluded_names", store=True, compute_sudo=True)

    compat.sql_constraints(
        locals(), ("model_uniq", "unique(model_id)", "This model is already in the list."))

    @api.depends("excluded_field_ids")
    def _compute_excluded_names(self):
        for rec in self:
            rec.excluded_names = ",".join(sorted(rec.excluded_field_ids.mapped("name")))

    @api.constrains("model_id")
    def _check_model(self):
        for rec in self:
            if is_blocked(rec.env, rec.model_id.model):
                raise ValidationError(rec.env._(
                    "%s holds technical or security data and cannot be opened to questions.", rec.model_id.name))

    @api.model
    def _missing_suggestions(self):
        """Usual business models that are installed but not in the list yet."""
        known = set(self.sudo().with_context(active_test=False).search([]).mapped("model"))
        return [(name, hint) for name, hint in SUGGESTED if name not in known and not is_blocked(self.env, name)]

    @api.model
    def _add_suggested(self):
        order = [name for name, _hint in SUGGESTED]
        return self.create([{
            "model_id": self.env["ir.model"]._get_id(name), "hint": hint, "sequence": (order.index(name) + 1) * 10,
        } for name, hint in self._missing_suggestions()])

    def action_add_suggested(self):
        added = self._add_suggested()
        message = self.env._("%s models added.", len(added)) if added else self.env._(
            "Nothing to add: all usual models that are installed are already in the list.")
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "type": "success" if added else "info", "message": message,
            "next": {"type": "ir.actions.client", "tag": "soft_reload"}}}
