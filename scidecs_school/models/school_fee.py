# -*- coding: utf-8 -*-
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command

from .compat import sql_constraints


class SchoolFeeHead(models.Model):
    _name = "school.fee.head"
    _inherit = ["school.mixin"]
    _description = "Fee Type"
    _order = "sequence, name"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    kind = fields.Selection([("tuition", "Tuition"), ("admission", "Admission"), ("exam", "Exam"), ("transport", "Transport"),
                             ("hostel", "Hostel"), ("library", "Library fine"), ("late", "Late fee"), ("other", "Other")],
                            required=True, default="tuition")
    product_id = fields.Many2one("product.product", string="Invoice product", ondelete="restrict", check_company=True,
                                 help="Sets the income account and taxes. Created without taxes when left empty.")
    active = fields.Boolean(default=True)

    sql_constraints(locals(), ("name_uniq", "unique(name, company_id)", "This fee type already exists."))

    @api.model_create_multi
    def create(self, vals_list):
        heads = super().create(vals_list)
        for head in heads.filtered(lambda h: not h.product_id):
            head.product_id = self.env["product.product"].sudo().create({
                "name": head.name, "type": "service", "list_price": 0, "company_id": head.company_id.id,
                "purchase_ok": False, "taxes_id": [Command.clear()], "supplier_taxes_id": [Command.clear()]})
        return heads

    def _invoice_line(self, label, amount):
        self.ensure_one()
        product = self.product_id
        taxes = product.sudo().taxes_id.filtered(lambda t: t.company_id == self.company_id or t.company_id in self.company_id.parent_ids)
        return Command.create({"product_id": product.id, "name": label, "quantity": 1, "price_unit": amount,
                               "tax_ids": [Command.set(taxes.ids)]})


class SchoolFeePlan(models.Model):
    _name = "school.fee.plan"
    _inherit = ["school.mixin"]
    _description = "Fee Plan"
    _order = "year_id desc, name"

    name = fields.Char(required=True)
    year_id = fields.Many2one("school.year", string="School year", required=True, check_company=True,
                              default=lambda self: self.env["school.year"]._current())
    grade_ids = fields.Many2many("school.grade", string="Classes", check_company=True)
    line_ids = fields.One2many("school.fee.plan.line", "plan_id", string="Fees for the year", copy=True)
    instalment_ids = fields.One2many("school.fee.instalment", "plan_id", string="Instalments", copy=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    total = fields.Monetary(string="Total for the year", compute="_compute_total", store=True)
    late_fee = fields.Monetary(string="Late fee per instalment", help="A fixed amount, charged only when someone presses Charge late fees. 0 means none.")
    late_grace_days = fields.Integer(string="Days of grace", default=7)
    late_head_id = fields.Many2one("school.fee.head", string="Late fee type", check_company=True)
    fee_ids = fields.One2many("school.fee", "plan_id", string="Student fees")
    active = fields.Boolean(default=True)

    sql_constraints(locals(), ("late", "check(late_fee >= 0 and late_grace_days >= 0)", "The late fee and the days of grace cannot be negative."))

    @api.depends("line_ids.amount")
    def _compute_total(self):
        for plan in self:
            plan.total = sum(plan.line_ids.mapped("amount"))

    @api.constrains("instalment_ids")
    def _check_instalments(self):
        for plan in self:
            if plan.instalment_ids and abs(sum(plan.instalment_ids.mapped("percent")) - 100) > 0.005:
                raise ValidationError(_("The instalments of %(plan)s add up to %(sum)g %%, not 100 %%.", plan=plan.name,
                                        sum=round(sum(plan.instalment_ids.mapped("percent")), 2)))

    @api.constrains("late_fee", "late_head_id")
    def _check_late_head(self):
        if any(plan.late_fee and not plan.late_head_id for plan in self):
            raise ValidationError(_("Choose the fee type used for the late fee."))

    def action_assign(self):
        self.ensure_one()
        return self._school_open(_("Bill students"), "school.fee.generate", view_mode="form", target="new",
                                 context={"default_plan_id": self.id})

    def action_open_fees(self):
        self.ensure_one()
        return self._school_open(self.name, "school.fee", [("plan_id", "=", self.id)])


class SchoolFeePlanLine(models.Model):
    _name = "school.fee.plan.line"
    _description = "Fee Plan Line"
    _order = "id"

    plan_id = fields.Many2one("school.fee.plan", required=True, ondelete="cascade", index=True)
    head_id = fields.Many2one("school.fee.head", string="Fee type", required=True, ondelete="restrict")
    amount = fields.Monetary(required=True)
    currency_id = fields.Many2one(related="plan_id.currency_id")
    company_id = fields.Many2one(related="plan_id.company_id", store=True, index=True)

    sql_constraints(locals(),
                    ("uniq", "unique(plan_id, head_id)", "Each fee type can be listed once per plan."),
                    ("amount", "check(amount > 0)", "The amount must be above zero."))


class SchoolFeeInstalment(models.Model):
    _name = "school.fee.instalment"
    _description = "Fee Instalment"
    _order = "date_due, id"

    plan_id = fields.Many2one("school.fee.plan", required=True, ondelete="cascade", index=True)
    name = fields.Char(required=True)
    percent = fields.Float(string="Share %", required=True)
    date_invoice = fields.Date(string="Invoice on", required=True, default=fields.Date.context_today,
                               help="Invoices with a later date wait as drafts and Odoo posts them on that day.")
    date_due = fields.Date(string="Pay by", required=True, default=fields.Date.context_today)
    company_id = fields.Many2one(related="plan_id.company_id", store=True, index=True)

    sql_constraints(locals(),
                    ("percent", "check(percent > 0 and percent <= 100)", "The share must be between 0 and 100 %."),
                    ("dates", "check(date_due >= date_invoice)", "The payment date cannot be before the invoice date."))


class SchoolConcession(models.Model):
    _name = "school.concession"
    _inherit = ["school.mixin", "mail.thread"]
    _description = "Fee Concession"
    _order = "id desc"

    student_id = fields.Many2one("school.student", string="Student", required=True, check_company=True, ondelete="restrict", index=True)
    year_id = fields.Many2one("school.year", string="School year", required=True, check_company=True,
                              default=lambda self: self.env["school.year"]._current())
    name = fields.Char(string="Reason", required=True, help="Printed on the invoice, for example Sibling concession.")
    kind = fields.Selection([("percent", "Percentage"), ("fixed", "Fixed amount for the year")], required=True, default="percent")
    value = fields.Float(required=True, tracking=True)
    head_ids = fields.Many2many("school.fee.head", string="Only for", check_company=True, help="Leave empty to apply to all fees of the plan.")
    state = fields.Selection([("draft", "To approve"), ("approved", "Approved"), ("refused", "Refused")], string="Status", default="draft",
                             required=True, tracking=True, copy=False)

    @api.constrains("value", "kind")
    def _check_value(self):
        for rec in self:
            if rec.value <= 0 or (rec.kind == "percent" and rec.value > 100):
                raise ValidationError(_("Enter an amount above zero, or a percentage up to 100."))

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("state", "draft") != "draft" for vals in vals_list):
            self._school_require("group_school_manager")
        return super().create(vals_list)

    def write(self, vals):
        if "state" in vals:
            self._school_require("group_school_manager")
        elif {"student_id", "year_id", "kind", "value", "head_ids"} & set(vals) and any(r.state == "approved" for r in self):
            raise UserError(_("An approved concession cannot be changed. Refuse it and make a new one."))
        return super().write(vals)

    def action_approve(self):
        self.write({"state": "approved"})
        billed = self.env["school.fee"].search([("student_id", "in", self.student_id.ids), ("invoice_ids", "!=", False),
                                                ("year_id", "in", self.year_id.ids)])
        if billed:
            return {"type": "ir.actions.client", "tag": "display_notification", "params": {
                "type": "warning", "sticky": True, "next": {"type": "ir.actions.client", "tag": "soft_reload"},
                "message": _("%s already has invoices for this year. They do not change: use a credit note for them.",
                             ", ".join(billed.student_id.mapped("name")))}}
        return True

    def action_refuse(self):
        self.write({"state": "refused"})


class SchoolFee(models.Model):
    """The fees of one student for one plan. All money lives in ordinary Odoo invoices and payments."""
    _name = "school.fee"
    _inherit = ["school.mixin", "mail.thread"]
    _description = "Student Fees"
    _order = "id desc"

    student_id = fields.Many2one("school.student", string="Student", required=True, check_company=True, ondelete="restrict", index=True)
    student_name = fields.Char(related="student_id.name", string="Student name")
    section_id = fields.Many2one(related="student_id.section_id", string="Section", store=True)
    plan_id = fields.Many2one("school.fee.plan", string="Fee plan", required=True, check_company=True, ondelete="restrict", index=True)
    plan_name = fields.Char(related="plan_id.name", string="Plan name")
    year_id = fields.Many2one(related="plan_id.year_id", string="School year", store=True)
    payer_id = fields.Many2one("res.partner", string="Billed to", required=True, index=True,
                               help="The main guardian unless you choose someone else. Only this person sees the fees on the portal.")
    invoice_ids = fields.One2many("account.move", "school_fee_id", string="Invoices")
    currency_id = fields.Many2one(related="company_id.currency_id")
    amount_billed = fields.Monetary(string="Billed", compute="_compute_amounts", store=True)
    amount_paid = fields.Monetary(string="Paid or credited", compute="_compute_amounts", store=True)
    amount_due = fields.Monetary(string="Due", compute="_compute_amounts", store=True)
    amount_coming = fields.Monetary(string="Not billed yet", compute="_compute_amounts", store=True)
    next_due = fields.Date(string="Oldest unpaid date", compute="_compute_amounts", store=True)
    is_overdue = fields.Boolean(string="Overdue", compute="_compute_is_overdue")

    sql_constraints(locals(), ("uniq", "unique(student_id, plan_id)", "This student already has this fee plan."))

    @api.depends("student_id", "plan_id")
    def _compute_display_name(self):
        for fee in self:
            fee.display_name = "%s, %s" % (fee.student_name or "", fee.plan_name or "")

    @api.depends("invoice_ids.state", "invoice_ids.amount_total_signed", "invoice_ids.amount_residual_signed", "invoice_ids.invoice_date_due")
    def _compute_amounts(self):
        for fee in self:
            posted = fee.invoice_ids.filtered(lambda m: m.state == "posted")
            fee.amount_billed = sum(posted.mapped("amount_total_signed"))
            fee.amount_due = sum(posted.mapped("amount_residual_signed"))
            fee.amount_paid = fee.amount_billed - fee.amount_due
            fee.amount_coming = sum(fee.invoice_ids.filtered(lambda m: m.state == "draft").mapped("amount_total_signed"))
            fee.next_due = min((m.invoice_date_due for m in posted if m.amount_residual_signed > 0 and m.invoice_date_due), default=False)

    @api.depends("next_due")
    def _compute_is_overdue(self):
        today = fields.Date.context_today(self)
        for fee in self:
            fee.is_overdue = bool(fee.next_due and fee.next_due < today)

    @api.onchange("student_id")
    def _onchange_student(self):
        if self.student_id:
            self.payer_id = self.student_id._main_guardian().partner_id

    # ------------------------------------------------------------------ billing
    @api.model
    def _shares(self, amount, percents, currency):
        """Split so that the parts always add up to the exact amount."""
        parts = [currency.round(amount * percent / 100.0) for percent in percents[:-1]]
        return parts + [currency.round(amount - sum(parts))]

    def _concessions(self):
        """{plan line: [(label, amount for the year)]}. A fee is never reduced below zero."""
        self.ensure_one()
        result = {line: [] for line in self.plan_id.line_ids}
        left = {line: line.amount for line in self.plan_id.line_ids}
        for concession in self.env["school.concession"].search(
                [("student_id", "=", self.student_id.id), ("year_id", "=", self.year_id.id), ("state", "=", "approved")], order="id"):
            budget = concession.value
            for line in self.plan_id.line_ids:
                if concession.head_ids and line.head_id not in concession.head_ids:
                    continue
                wanted = line.amount * concession.value / 100.0 if concession.kind == "percent" else budget
                amount = min(self.currency_id.round(wanted), left[line])
                if amount > 0:
                    result[line].append((concession.name, amount))
                    left[line] -= amount
                    budget -= amount
        return result

    def action_create_invoices(self):
        """One invoice per instalment. Today's and earlier ones are posted; Odoo posts later ones on their date."""
        self._school_require("group_school_fees")
        today = fields.Date.context_today(self)
        for fee in self:
            plan = fee.plan_id
            if fee.invoice_ids.filtered(lambda m: m.state != "cancel" and m.school_kind == "instalment"):
                raise UserError(_("%s already has invoices for this plan.", fee.student_name))
            if not plan.line_ids or not plan.instalment_ids:
                raise UserError(_("Add fees and instalments to the plan %s first.", plan.name))
            instalments = plan.instalment_ids.sorted(lambda i: (i.date_due, i.id))
            percents = instalments.mapped("percent")
            commands = [[] for _i in instalments]
            totals = [0.0] * len(instalments)
            for line, concessions in fee._concessions().items():
                entries = [(line.head_id.name, line.amount, 1)] + [
                    ("%s: %s" % (label, line.head_id.name), amount, -1) for label, amount in concessions]
                for label, amount, sign in entries:
                    for index, share in enumerate(fee._shares(amount, percents, fee.currency_id)):
                        if share:
                            commands[index].append(line.head_id._invoice_line(label, sign * share))
                            totals[index] += sign * share
            moves = self.env["account.move"]
            for instalment, lines, total in zip(instalments, commands, totals):
                if fee.currency_id.compare_amounts(total, 0) <= 0:
                    continue  # fully covered by a concession
                moves |= fee._create_invoice(instalment.name, lines, instalment.date_invoice, instalment.date_due, "instalment",
                                             late_date=instalment.date_invoice > today)
            if not moves:
                fee.message_post(body=_("Nothing to bill: the concessions cover all fees of this plan."))
        return True

    def _create_invoice(self, label, lines, date_invoice, date_due, kind, late_date=False):
        self.ensure_one()
        return self.env["account.move"]._school_invoice(
            self.student_id, self.payer_id, lines, date_invoice, date_due, kind,
            "%s, %s" % (self.plan_name, label), fee=self, wait=late_date)

    def action_charge_late_fee(self):
        """Once per overdue instalment. Pressing it again never charges the same instalment twice."""
        self._school_require("group_school_fees")
        today = fields.Date.context_today(self)
        created = self.env["account.move"]
        for fee in self:
            plan = fee.plan_id
            if not plan.late_fee:
                continue
            for move in fee.invoice_ids.filtered(lambda m: m.state == "posted" and m.school_kind == "instalment" and m.amount_residual > 0):
                if move.invoice_date_due + timedelta(days=plan.late_grace_days) >= today:
                    continue
                if move.school_late_move_ids.filtered(lambda m: m.state != "cancel"):
                    continue
                label = _("Late fee for %s", move.name)
                late = fee._create_invoice(label, [plan.late_head_id._invoice_line(label, plan.late_fee)], today, today, "late")
                late.school_late_for_id = move
                created |= late
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "type": "success" if created else "info", "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            "message": _("%s late fees charged.", len(created)) if created else _("No instalment qualifies for a late fee.")}}

    def action_receive_payment(self):
        self.ensure_one()
        moves = self.invoice_ids.filtered(lambda m: m.state == "posted" and m.amount_residual > 0)
        if not moves:
            raise UserError(_("There is nothing to pay."))
        return moves.action_register_payment()

    def action_open_invoices(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("scidecs_school.action_school_invoice")
        action.update(domain=[("school_fee_id", "=", self.id)], context={}, display_name=self.display_name)
        return action

    def action_remind(self):
        """Email the payer the overdue amount."""
        sent = 0
        for fee in self.filtered(lambda f: f.is_overdue and f.payer_id.email):
            overdue = fee.invoice_ids.filtered(lambda m: m.state == "posted" and m.amount_residual > 0
                                               and m.invoice_date_due < fields.Date.context_today(self))
            rows = Markup("").join(Markup("<li>%s: %s %s, %s</li>") % (
                move.name, "%.2f" % move.amount_residual, move.currency_id.name, _("due on %s", move.invoice_date_due)) for move in overdue)
            fee.message_notify(partner_ids=fee.payer_id.ids, subject=_("Fee reminder for %s", fee.student_name),
                               body=Markup("<p>%s</p><ul>%s</ul>") % (_("These fees for %s are overdue:", fee.student_name), rows))
            sent += 1
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "type": "success" if sent else "warning",
            "message": _("%s reminders sent.", sent) if sent else _("No reminder sent: nothing is overdue, or the payer has no email address.")}}


class AccountMove(models.Model):
    _inherit = "account.move"

    school_student_id = fields.Many2one("school.student", string="Student", index="btree_not_null", ondelete="restrict", copy=False)
    school_fee_id = fields.Many2one("school.fee", string="Student fees", index="btree_not_null", ondelete="restrict", copy=False)
    school_kind = fields.Selection([("instalment", "Instalment"), ("late", "Late fee"), ("other", "Single charge")],
                                   string="School charge", copy=False)
    school_late_for_id = fields.Many2one("account.move", string="Late fee for", index="btree_not_null", copy=False, ondelete="set null")
    school_late_move_ids = fields.One2many("account.move", "school_late_for_id", string="Late fees")

    @api.model
    def _school_invoice(self, student, payer, lines, date_invoice, date_due, kind, label, fee=None, wait=False):
        if not payer:
            raise UserError(_("%s has no guardian to bill. Add one first.", student.name))
        move = self.with_company(student.company_id).create({
            "move_type": "out_invoice", "partner_id": payer.id, "company_id": student.company_id.id,
            "invoice_date": date_invoice, "invoice_payment_term_id": False, "invoice_date_due": date_due,
            "ref": "%s: %s" % (student.display_name, label), "invoice_line_ids": lines,
            "school_student_id": student.id, "school_fee_id": fee.id if fee else False, "school_kind": kind})
        if wait:
            move.auto_post = "at_date"
        else:
            move.action_post()
        return move


class AccountPayment(models.Model):
    _inherit = "account.payment"

    def _school_receipt_moves(self):
        self.ensure_one()
        return self.reconciled_invoice_ids.filtered("school_student_id")
