# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SchoolFeeGenerate(models.TransientModel):
    _name = "school.fee.generate"
    _inherit = ["school.mixin"]
    _description = "Bill Students"

    plan_id = fields.Many2one("school.fee.plan", string="Fee plan", required=True, check_company=True)
    section_ids = fields.Many2many("school.section", string="Sections", check_company=True,
                                   compute="_compute_section_ids", store=True, readonly=False)
    student_ids = fields.Many2many("school.student", string="Students", check_company=True,
                                   compute="_compute_student_ids", store=True, readonly=False)
    skipped = fields.Char(string="Left out", compute="_compute_skipped")

    @api.depends("plan_id")
    def _compute_section_ids(self):
        for wizard in self:
            wizard.section_ids = self.env["school.section"].search(
                [("grade_id", "in", wizard.plan_id.grade_ids.ids), ("year_id", "=", wizard.plan_id.year_id.id)])

    @api.depends("section_ids", "plan_id")
    def _compute_student_ids(self):
        for wizard in self:
            billed = wizard.plan_id.fee_ids.filtered("invoice_ids").student_id
            wizard.student_ids = wizard.section_ids.student_ids.filtered(lambda s: s.state == "active") - billed

    @api.depends("student_ids")
    def _compute_skipped(self):
        for wizard in self:
            missing = wizard.student_ids.filtered(lambda s: not s._main_guardian())
            wizard.skipped = _("No guardian to bill: %s", ", ".join(missing.mapped("name"))) if missing else False

    def action_generate(self):
        self.ensure_one()
        self._school_require("group_school_fees")
        fees = self.env["school.fee"]
        for student in self.student_ids:
            payer = student._main_guardian().partner_id
            if not payer:
                continue
            fee = fees.search([("student_id", "=", student.id), ("plan_id", "=", self.plan_id.id)], limit=1)
            if fee.invoice_ids:
                continue
            fees |= fee or fees.create({"student_id": student.id, "plan_id": self.plan_id.id, "payer_id": payer.id,
                                        "company_id": self.plan_id.company_id.id})
        if not fees:
            raise UserError(_("There is no one to bill. Check that the students are enrolled, not billed yet and have a guardian."))
        fees.action_create_invoices()
        return self._school_open(self.plan_id.name, "school.fee", [("id", "in", fees.ids)])


class SchoolFeeCharge(models.TransientModel):
    _name = "school.fee.charge"
    _inherit = ["school.mixin"]
    _description = "Charge a Fee"

    student_ids = fields.Many2many("school.student", string="Students", required=True, check_company=True)
    head_id = fields.Many2one("school.fee.head", string="Fee type", required=True, check_company=True)
    label = fields.Char(string="Text on the invoice")
    amount = fields.Monetary(string="Amount per student", required=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_due = fields.Date(string="Pay by", required=True, default=fields.Date.context_today)
    loan_id = fields.Many2one("school.book.loan")

    def action_charge(self):
        self.ensure_one()
        self._school_require("group_school_fees")
        if self.amount <= 0:
            raise UserError(_("The amount must be above zero."))
        if self.loan_id and self.loan_id.fine_state != "open":
            raise UserError(_("This fine is already settled."))
        moves = self.env["account.move"]
        today = fields.Date.context_today(self)
        label = self.label or self.head_id.name
        for student in self.student_ids:
            moves |= moves._school_invoice(student, student._main_guardian().partner_id, [self.head_id._invoice_line(label, self.amount)],
                                           today, max(self.date_due, today), "other", label)
        if self.loan_id:
            self.loan_id.fine_state = "charged"
        action = self.env["ir.actions.act_window"]._for_xml_id("scidecs_school.action_school_invoice")
        action.update(domain=[("id", "in", moves.ids)], context={})
        return action
