# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SchoolCertificate(models.Model):
    _name = "school.certificate"
    _inherit = ["school.mixin", "mail.thread"]
    _description = "Transfer Certificate"
    _order = "id desc"

    name = fields.Char(string="Number", readonly=True, copy=False)
    student_id = fields.Many2one("school.student", string="Student", required=True, check_company=True, ondelete="restrict", index=True)
    section_id = fields.Many2one("school.section", string="Last class", compute="_compute_section_id", store=True, readonly=False)
    request_date = fields.Date(string="Requested on", default=fields.Date.context_today, required=True)
    leaving_date = fields.Date(string="Last day at school", default=fields.Date.context_today, required=True)
    issue_date = fields.Date(string="Issued on", readonly=True, copy=False)
    reason = fields.Selection([("move", "Family is moving"), ("school", "Joining another school"), ("completed", "Completed school"),
                               ("health", "Health"), ("other", "Other")], required=True, default="school", tracking=True)
    conduct = fields.Selection([("excellent", "Excellent"), ("good", "Good"), ("satisfactory", "Satisfactory")], default="good", required=True)
    qualified = fields.Selection([("yes", "Yes"), ("no", "No"), ("na", "Not applicable")], default="yes", required=True,
                                 string="Qualified for the next class")
    remark = fields.Text()
    fees_due = fields.Monetary(string="Fees still due", compute="_compute_dues", compute_sudo=True)
    books_due = fields.Integer(string="Library books not returned", compute="_compute_dues", compute_sudo=True)
    has_dues = fields.Boolean(compute="_compute_dues", compute_sudo=True)
    accept_dues = fields.Boolean(string="Issue in spite of open dues", tracking=True, help="Only the school manager can tick this.")
    currency_id = fields.Many2one(related="company_id.currency_id")
    state = fields.Selection([("draft", "Requested"), ("approved", "Approved"), ("issued", "Issued"), ("cancelled", "Cancelled")], string="Status",
                             default="draft", required=True, tracking=True, copy=False)

    @api.depends("student_id")
    def _compute_section_id(self):
        for rec in self:
            rec.section_id = rec.student_id.section_id

    @api.depends("student_id")
    def _compute_dues(self):
        for rec in self:
            rec.fees_due = rec.student_id._open_fees() if rec.student_id else 0
            rec.books_due = self.env["school.book.loan"].search_count(
                [("student_id", "=", rec.student_id.id), ("state", "=", "issued")]) if rec.student_id else 0
            rec.has_dues = rec.fees_due > 0 or rec.books_due > 0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("state", "draft") != "draft" or vals.get("accept_dues"):
                self._school_require("group_school_manager")
            company = self.env["res.company"].browse(vals.get("company_id") or self.env.company.id)
            vals["name"] = self.env["ir.sequence"].with_company(company).next_by_code("school.certificate")
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("state") in ("approved", "issued") or "accept_dues" in vals:
            self._school_require("group_school_manager")
        if set(vals) - {"state"} and any(r.state == "issued" for r in self) and not self.env.context.get("school_issue"):
            raise UserError(_("An issued certificate cannot be changed. Cancel it and make a new one."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_issued(self):
        if any(r.issue_date for r in self):
            raise UserError(_("An issued certificate cannot be deleted. Cancel it instead."))

    def _check_dues(self):
        for rec in self:
            if rec.has_dues and not rec.accept_dues:
                raise UserError(_("%(name)s still has open dues: %(books)s library books, fees %(fees).2f %(currency)s.",
                                  name=rec.student_id.name, books=rec.books_due, fees=rec.fees_due, currency=rec.currency_id.name))

    def action_approve(self):
        self._check_dues()
        self.write({"state": "approved"})

    def action_issue(self):
        """Close the student's record: class, bus pass and hostel bed end on the last day."""
        self._school_require("group_school_manager")
        for rec in self:
            if rec.state != "approved":
                raise UserError(_("Approve the certificate first."))
            rec._check_dues()
            student = rec.student_id
            state = "graduated" if rec.reason == "completed" else "left"
            rec.with_context(school_issue=True).write({"state": "issued", "issue_date": fields.Date.context_today(rec)})
            student.state = state
            student.enrolment_ids.filtered(lambda e: e.year_id == rec.section_id.year_id).result = state
            for model in ("school.bus.pass", "school.bed"):
                self.env[model].search([("student_id", "=", student.id), ("state", "=", "active")])._end(rec.leaving_date)

    def action_cancel(self):
        """Cancelling an issued certificate brings the student back to the class."""
        for rec in self:
            if rec.state == "issued":
                self._school_require("group_school_manager")
                rec.student_id.state = "active"
                rec.student_id.enrolment_ids.filtered(lambda e: e.year_id == rec.section_id.year_id).result = "current"
            rec.state = "cancelled"
