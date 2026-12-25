# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .compat import sql_constraints


class SchoolBook(models.Model):
    _name = "school.book"
    _inherit = ["school.mixin"]
    _description = "Library Book"
    _order = "name"

    name = fields.Char(string="Title", required=True)
    author = fields.Char()
    isbn = fields.Char(string="ISBN")
    publisher = fields.Char()
    category = fields.Char()
    shelf = fields.Char()
    copy_ids = fields.One2many("school.book.copy", "book_id", string="Copies")
    copies_total = fields.Integer(string="Copies owned", compute="_compute_copies", store=True)
    copies_free = fields.Integer(string="Available", compute="_compute_copies", store=True)
    active = fields.Boolean(default=True)

    @api.depends("copy_ids.state")
    def _compute_copies(self):
        for book in self:
            states = book.copy_ids.mapped("state")
            book.copies_total = len(states) - states.count("lost")
            book.copies_free = states.count("free")


class SchoolBookCopy(models.Model):
    _name = "school.book.copy"
    _description = "Book Copy"
    _rec_names_search = ["name", "book_id.name"]
    _order = "name"

    name = fields.Char(string="Accession no.", required=True, index=True, help="The number or barcode on the copy.")
    book_id = fields.Many2one("school.book", string="Book", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="book_id.company_id", store=True, index=True)
    loan_ids = fields.One2many("school.book.loan", "copy_id", string="Loans")
    is_lost = fields.Boolean(string="Lost or withdrawn")
    state = fields.Selection([("free", "Available"), ("out", "On loan"), ("lost", "Lost or withdrawn")], string="Status", compute="_compute_state", store=True)

    sql_constraints(locals(), ("uniq", "unique(name, company_id)", "This accession number is already used."))

    @api.depends("is_lost", "loan_ids.state")
    def _compute_state(self):
        for copy in self:
            copy.state = "lost" if copy.is_lost else "out" if "issued" in copy.loan_ids.mapped("state") else "free"

    @api.depends("name", "book_id.name")
    def _compute_display_name(self):
        for copy in self:
            copy.display_name = "[%s] %s" % (copy.name, copy.book_id.name)


class SchoolBookLoan(models.Model):
    _name = "school.book.loan"
    _inherit = ["school.mixin"]
    _description = "Library Loan"
    _order = "date_issue desc, id desc"

    copy_id = fields.Many2one("school.book.copy", string="Copy", required=True, ondelete="restrict", index=True,
                              domain="[('state', '=', 'free')]", check_company=True)
    book_id = fields.Many2one(related="copy_id.book_id", store=True)
    book_name = fields.Char(related="copy_id.book_id.name", string="Title")
    student_id = fields.Many2one("school.student", string="Student", index=True, ondelete="restrict", check_company=True)
    employee_id = fields.Many2one("hr.employee", string="Staff member", index=True, ondelete="restrict", check_company=True)
    date_issue = fields.Date(string="Issued on", required=True, default=fields.Date.context_today)
    date_due = fields.Date(string="Return by", required=True, default=lambda self: fields.Date.context_today(self) + timedelta(
        days=self.env.company.school_loan_days))
    date_return = fields.Date(string="Returned on", readonly=True, copy=False)
    state = fields.Selection([("issued", "On loan"), ("returned", "Returned"), ("lost", "Lost")], string="Status", default="issued", required=True, copy=False)
    days_late = fields.Integer(string="Days late", compute="_compute_late")
    fine = fields.Monetary(compute="_compute_late")
    currency_id = fields.Many2one(related="company_id.currency_id")
    fine_state = fields.Selection([("open", "To settle"), ("charged", "Invoiced"), ("waived", "Waived")], string="Fine status", default="open", copy=False, readonly=True)

    @api.depends("copy_id", "student_id", "employee_id")
    def _compute_display_name(self):
        for loan in self:
            loan.display_name = "%s, %s" % (loan.copy_id.display_name or "", loan.student_id.name or loan.employee_id.name or "")

    @api.depends("date_due", "date_return", "student_id")
    def _compute_late(self):
        today = fields.Date.context_today(self)
        for loan in self:
            days = ((loan.date_return or today) - loan.date_due).days if loan.date_due else 0
            loan.days_late = max(days, 0)
            loan.fine = loan.days_late * loan.company_id.sudo().school_fine_per_day if loan.student_id else 0

    @api.constrains("student_id", "employee_id")
    def _check_borrower(self):
        if any(bool(loan.student_id) == bool(loan.employee_id) for loan in self):
            raise ValidationError(_("Choose either a student or a staff member."))

    @api.constrains("copy_id", "state", "date_issue", "date_due")
    def _check_copy(self):
        for loan in self:
            if loan.date_due < loan.date_issue:
                raise ValidationError(_("The return date cannot be before the issue date."))
            if loan.state != "issued":
                continue
            if loan.copy_id.is_lost:
                raise ValidationError(_("%s is marked as lost.", loan.copy_id.display_name))
            if self.sudo().search_count([("copy_id", "=", loan.copy_id.id), ("state", "=", "issued"), ("id", "!=", loan.id)]):
                raise ValidationError(_("%s is already on loan.", loan.copy_id.display_name))
            limit = loan.company_id.school_loan_limit
            if loan.student_id and limit and self.sudo().search_count(
                    [("student_id", "=", loan.student_id.id), ("state", "=", "issued")]) > limit:
                raise ValidationError(_("%(name)s already has %(limit)s books.", name=loan.student_id.name, limit=limit))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_open(self):
        if any(loan.state == "issued" for loan in self):
            raise UserError(_("Return the book before deleting the loan."))

    def action_return(self):
        self.filtered(lambda l: l.state == "issued").write({"state": "returned", "date_return": fields.Date.context_today(self)})

    def action_lost(self):
        for loan in self.filtered(lambda l: l.state == "issued"):
            loan.write({"state": "lost", "date_return": fields.Date.context_today(self)})
            loan.copy_id.is_lost = True

    def action_waive(self):
        self.write({"fine_state": "waived"})

    def action_charge_fine(self):
        """Opens the one-off charge form. The loan is marked as invoiced when the invoice exists."""
        self.ensure_one()
        if self.state == "issued" or not self.fine or self.fine_state != "open":
            raise UserError(_("There is no open fine on this loan."))
        head = self.env["school.fee.head"].search([("kind", "=", "library"), ("company_id", "=", self.company_id.id)], limit=1)
        return self._school_open(_("Charge library fine"), "school.fee.charge", view_mode="form", target="new", context={
            "default_student_ids": self.student_id.ids, "default_amount": self.fine, "default_head_id": head.id,
            "default_loan_id": self.id, "default_label": _("Library fine: %s", self.book_name)})
