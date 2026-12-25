# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class SchoolOverview(models.TransientModel):
    """First screen of the app: today's figures, each one a link to its records."""
    _name = "school.overview"
    _inherit = ["school.mixin"]
    _description = "School Overview"

    year_id = fields.Many2one("school.year", compute="_compute_figures")
    has_students = fields.Boolean(compute="_compute_figures")
    is_office = fields.Boolean(compute="_compute_figures")
    is_fees = fields.Boolean(compute="_compute_figures")
    students = fields.Integer(compute="_compute_figures")
    admissions = fields.Integer(compute="_compute_figures")
    registers_missing = fields.Integer(compute="_compute_figures")
    absent_today = fields.Integer(compute="_compute_figures")
    marks_missing = fields.Integer(compute="_compute_figures")
    books_late = fields.Integer(compute="_compute_figures")
    fees_overdue = fields.Monetary(compute="_compute_figures")
    fees_due = fields.Monetary(compute="_compute_figures")
    currency_id = fields.Many2one(related="company_id.currency_id")
    holiday = fields.Char(compute="_compute_figures")

    def _compute_display_name(self):
        for rec in self:
            rec.display_name = _("Overview")

    def _domains(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        company = ("company_id", "=", self.company_id.id)
        year = self.env["school.year"]._current(self.company_id)
        taken = self.env["school.attendance"].search([("date", "=", today), ("state", "=", "done"), company]).section_id
        return {
            "students": ("school.student", [company, ("state", "=", "active")]),
            "admissions": ("school.admission", [company, ("state", "in", ("enquiry", "applied", "offered"))]),
            "registers_missing": ("school.section", [company, ("year_id", "=", year.id), ("student_count", ">", 0), ("id", "not in", taken.ids)]),
            "absent_today": ("school.attendance.line", [company, ("date", "=", today), ("status", "=", "absent"), ("state", "=", "done")]),
            "marks_missing": ("school.mark", [company, ("exam_state", "=", "marks"), ("status", "=", "pending")]),
            "books_late": ("school.book.loan", [company, ("state", "=", "issued"), ("date_due", "<", today)]),
            "fees_due": ("school.fee", [company, ("amount_due", ">", 0)]),
            "fees_overdue": ("school.fee", [company, ("amount_due", ">", 0), ("next_due", "<", today)]),
        }

    @api.depends("company_id")
    def _compute_figures(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.year_id = self.env["school.year"]._current(rec.company_id)
            rec.is_office = rec._school_allowed("group_school_office")
            rec.is_fees = rec._school_allowed("group_school_fees")
            holiday = self.env["school.event"].search([("kind", "=", "holiday"), ("grade_ids", "=", False), ("date_start", "<=", today),
                                                       ("date_end", ">=", today), ("company_id", "=", rec.company_id.id)], limit=1)
            rec.holiday = holiday.name
            for key, (model, domain) in rec._domains().items():
                value = 0
                if self.env[model].check_access_rights("read", raise_exception=False):
                    if key == "fees_due":
                        value = sum(self.env[model].search(domain).mapped("amount_due"))
                    elif key == "fees_overdue":
                        moves = self.env[model].search(domain).invoice_ids
                        value = sum(moves.filtered(lambda m: m.state == "posted" and m.invoice_date_due and m.invoice_date_due < today)
                                    .mapped("amount_residual_signed"))
                    else:
                        value = self.env[model].search_count(domain)
                rec[key] = value
            if rec.holiday or not (rec.year_id and rec.year_id.date_start <= today <= rec.year_id.date_end):
                rec.registers_missing = 0
            rec.has_students = bool(rec.students)

    @api.model
    def _open(self):
        """Overview, or the set-up form while the school has no school year."""
        if not self.env["school.year"].search_count([("company_id", "=", self.env.company.id)], limit=1) \
                and self._school_allowed("group_school_manager"):
            return self.env["school.setup"]._school_open(_("Set up your school"), "school.setup", view_mode="form")
        return self._school_open(_("Overview"), "school.overview", res_id=self.create({}).id)

    def action_open(self):
        self.ensure_one()
        key = self.env.context.get("figure")
        model, domain = self._domains()[key]
        names = {"students": _("Students"), "admissions": _("Open admissions"), "registers_missing": _("Attendance not taken today"),
                 "absent_today": _("Absent today"), "marks_missing": _("Marks to enter"), "books_late": _("Books not returned in time"),
                 "fees_due": _("Unpaid fees"), "fees_overdue": _("Overdue fees")}
        return self._school_open(names[key], model, domain)
