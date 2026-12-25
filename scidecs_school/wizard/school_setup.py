# -*- coding: utf-8 -*-
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

SCALE = [("A+", 90, "Outstanding"), ("A", 80, "Excellent"), ("B", 70, "Very good"), ("C", 60, "Good"),
         ("D", 50, "Fair"), ("E", 35, "Pass"), ("F", 0, "Needs improvement")]
FEE_HEADS = [("Tuition fee", "tuition"), ("Admission fee", "admission"), ("Exam fee", "exam"), ("Transport fee", "transport"),
             ("Hostel fee", "hostel"), ("Library fine", "library"), ("Late fee", "late")]


def _rows(text):
    seen = []
    for row in (text or "").replace(",", "\n").splitlines():
        row = row.strip()
        if row and row not in seen:
            seen.append(row)
    return seen


class SchoolSetup(models.TransientModel):
    _name = "school.setup"
    _inherit = ["school.mixin"]
    _description = "Set Up Your School"

    def _default_start(self):
        """April in India and its neighbours' calendar, September elsewhere. Editable."""
        today = fields.Date.context_today(self)
        month = 4 if self.env.company.country_id.code in (False, "IN", "JP") else 9
        start = date(today.year, month, 1)
        return start if start <= today else start - relativedelta(years=1)

    date_start = fields.Date(string="School year starts", required=True, default=_default_start)
    date_end = fields.Date(string="School year ends", required=True, compute="_compute_year", store=True, readonly=False, precompute=True)
    year_name = fields.Char(string="Name of the year", required=True, compute="_compute_year", store=True, readonly=False, precompute=True)
    classes = fields.Text(required=True, default=lambda self: "\n".join("Class %s" % n for n in range(1, 11)), help="One per line, lowest class first.")
    sections = fields.Char(string="Sections in each class", required=True, default="A", help="Separated by commas, for example A, B")
    seats = fields.Integer(string="Seats per section", default=40)
    subjects = fields.Text(default="English\nMathematics\nScience\nSocial Studies\nSecond Language\nComputer Studies\nArt\nPhysical Education",
                           help="One per line. Every class starts with all of them; adjust them later per class.")
    period_start = fields.Float(string="First period starts", default=8.5)
    period_minutes = fields.Integer(string="Minutes per period", default=40)
    period_count = fields.Integer(string="Periods per day", default=8)
    break_after = fields.Integer(string="Break after period", default=4)
    break_minutes = fields.Integer(string="Break minutes", default=30)

    @api.depends("date_start")
    def _compute_year(self):
        for rec in self:
            rec.date_end = rec.date_start + relativedelta(years=1, days=-1) if rec.date_start else False
            rec.year_name = "%s-%s" % (rec.date_start.year, str(rec.date_end.year)[2:]) if rec.date_start else False

    def action_create(self):
        """Create what is missing. Running it again never duplicates anything."""
        self.ensure_one()
        self._school_require("group_school_manager")
        company = self.company_id
        classes, sections, subjects = _rows(self.classes), _rows(self.sections), _rows(self.subjects)
        if not classes or not sections:
            raise UserError(_("Enter at least one class and one section."))
        if not (0 < self.period_count <= 15 and 5 <= self.period_minutes <= 240 and 0 <= self.break_minutes <= 240):
            raise UserError(_("Check the periods: 1 to 15 a day, 5 to 240 minutes each."))

        def get(model, name, **vals):
            found = self.env[model].with_context(active_test=False).search([("name", "=", name), ("company_id", "=", company.id)], limit=1)
            return found or self.env[model].create(dict(vals, name=name, company_id=company.id))

        year = get("school.year", self.year_name, date_start=self.date_start, date_end=self.date_end)
        subject_records = self.env["school.subject"]
        for index, name in enumerate(subjects, 1):
            subject_records |= get("school.subject", name, sequence=index * 10)
        Section = self.env["school.section"].with_context(active_test=False)
        for index, name in enumerate(classes, 1):
            grade = get("school.grade", name, sequence=index * 10, subject_ids=[Command.set(subject_records.ids)])
            for section in sections:
                if not Section.search_count([("grade_id", "=", grade.id), ("year_id", "=", year.id), ("name", "=", section)]):
                    Section.create({"grade_id": grade.id, "year_id": year.id, "name": section, "capacity": self.seats,
                                    "company_id": company.id})
        if not self.env["school.period"].search_count([("company_id", "=", company.id)]):
            minutes = round(self.period_start * 60)
            for number in range(1, self.period_count + 1):
                self._period(_("Period %s", number), minutes, self.period_minutes)
                minutes += self.period_minutes
                if number == self.break_after and self.break_minutes and number < self.period_count:
                    self._period(_("Break"), minutes, self.break_minutes, True)
                    minutes += self.break_minutes
        if not self.env["school.grade.scale"].search_count([("company_id", "=", company.id)]):
            self.env["school.grade.scale"].create({"name": _("Standard"), "company_id": company.id, "line_ids": [
                Command.create({"name": n, "min_percent": p, "description": d}) for n, p, d in SCALE]})
        if not self.env["school.fee.head"].search_count([("company_id", "=", company.id)]):
            self.env["school.fee.head"].create([{"name": n, "kind": k, "sequence": i * 10, "company_id": company.id}
                                                for i, (n, k) in enumerate(FEE_HEADS, 1)])
        return self.env["school.overview"]._open()

    def _period(self, name, minutes, length, is_break=False):
        if minutes + length > 24 * 60:
            raise UserError(_("The school day would run past midnight. Check the periods."))
        self.env["school.period"].create({"name": name, "time_start": minutes / 60, "time_end": (minutes + length) / 60,
                                          "is_break": is_break, "company_id": self.company_id.id})
