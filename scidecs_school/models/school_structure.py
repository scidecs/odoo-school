# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command

from .compat import sql_constraints


class SchoolYear(models.Model):
    _name = "school.year"
    _inherit = ["school.mixin"]
    _description = "School Year"
    _order = "date_start desc"

    name = fields.Char(required=True, help="For example 2026-27")
    date_start = fields.Date(string="Starts", required=True)
    date_end = fields.Date(string="Ends", required=True)
    term_ids = fields.One2many("school.term", "year_id", string="Terms")
    section_ids = fields.One2many("school.section", "year_id", string="Sections")
    is_current = fields.Boolean(string="Current", compute="_compute_is_current", search="_search_is_current")

    sql_constraints(locals(),
                    ("name_uniq", "unique(name, company_id)", "This school year already exists."),
                    ("dates", "check(date_end > date_start)", "The school year must end after it starts."))

    @api.constrains("date_start", "date_end", "company_id")
    def _check_overlap(self):
        for year in self:
            if self.search_count([("id", "!=", year.id), ("company_id", "=", year.company_id.id),
                                  ("date_start", "<=", year.date_end), ("date_end", ">=", year.date_start)]):
                raise ValidationError(_("School years cannot overlap."))

    def _compute_is_current(self):
        today = fields.Date.context_today(self)
        for year in self:
            year.is_current = bool(year.date_start and year.date_end and year.date_start <= today <= year.date_end)

    def _search_is_current(self, operator, value):
        today = fields.Date.context_today(self)
        ids = self.sudo().search([("date_start", "<=", today), ("date_end", ">=", today)]).ids
        values = value if isinstance(value, (list, tuple, set, frozenset)) else [value]
        wanted = any(values) if operator in ("=", "in") else not any(values)
        return [("id", "in" if wanted else "not in", ids)]

    @api.model
    def _current(self, company=None):
        """The running year, else the next one to start, else the latest."""
        company = company or self.env.company
        today = fields.Date.context_today(self)
        base = [("company_id", "=", company.id)]
        return (self.search(base + [("date_start", "<=", today), ("date_end", ">=", today)], limit=1)
                or self.search(base + [("date_start", ">", today)], order="date_start", limit=1)
                or self.search(base, limit=1))


class SchoolTerm(models.Model):
    _name = "school.term"
    _description = "School Term"
    _order = "date_start"

    name = fields.Char(required=True)
    year_id = fields.Many2one("school.year", string="School year", required=True, ondelete="cascade", index=True)
    date_start = fields.Date(string="Starts", required=True)
    date_end = fields.Date(string="Ends", required=True)
    company_id = fields.Many2one(related="year_id.company_id", store=True, index=True)

    @api.constrains("date_start", "date_end", "year_id")
    def _check_dates(self):
        for term in self:
            if term.date_end <= term.date_start:
                raise ValidationError(_("The term must end after it starts."))
            if term.date_start < term.year_id.date_start or term.date_end > term.year_id.date_end:
                raise ValidationError(_("The term must lie within its school year."))
            if self.search_count([("id", "!=", term.id), ("year_id", "=", term.year_id.id),
                                  ("date_start", "<=", term.date_end), ("date_end", ">=", term.date_start)]):
                raise ValidationError(_("Terms cannot overlap."))


class SchoolRoom(models.Model):
    _name = "school.room"
    _inherit = ["school.mixin"]
    _description = "School Room"
    _order = "name"

    name = fields.Char(required=True)
    capacity = fields.Integer()
    active = fields.Boolean(default=True)

    sql_constraints(locals(), ("name_uniq", "unique(name, company_id)", "This room already exists."))


class SchoolSubject(models.Model):
    _name = "school.subject"
    _inherit = ["school.mixin"]
    _description = "School Subject"
    _order = "sequence, name"

    name = fields.Char(required=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    sql_constraints(locals(), ("name_uniq", "unique(name, company_id)", "This subject already exists."))


class SchoolGrade(models.Model):
    _name = "school.grade"
    _inherit = ["school.mixin"]
    _description = "Class"
    _order = "sequence, id"

    name = fields.Char(string="Class", required=True, help="For example Class 5 or Grade 5")
    sequence = fields.Integer(default=10)
    subject_ids = fields.Many2many("school.subject", string="Subjects", check_company=True,
                                   help="New sections of this class start with these subjects.")
    section_ids = fields.One2many("school.section", "grade_id", string="Sections")
    active = fields.Boolean(default=True)

    sql_constraints(locals(), ("name_uniq", "unique(name, company_id)", "This class already exists."))


class SchoolSection(models.Model):
    _name = "school.section"
    _inherit = ["school.mixin"]
    _description = "Class Section"
    _order = "year_id desc, grade_sequence, grade_id, name"

    name = fields.Char(string="Section", required=True, default="A")
    grade_id = fields.Many2one("school.grade", string="Class", required=True, index=True, ondelete="restrict",
                               check_company=True)
    grade_sequence = fields.Integer(related="grade_id.sequence", store=True)
    year_id = fields.Many2one("school.year", string="School year", required=True, index=True, ondelete="restrict",
                              check_company=True, default=lambda self: self.env["school.year"]._current())
    class_teacher_id = fields.Many2one("hr.employee", string="Class teacher", check_company=True)
    class_teacher_name = fields.Char(related="class_teacher_id.name", string="Class teacher name")
    room_id = fields.Many2one("school.room", string="Home room", check_company=True)
    capacity = fields.Integer(string="Seats", default=40, help="0 means no limit.")
    allocation_ids = fields.One2many("school.allocation", "section_id", string="Subjects and teachers")
    # Every enrolled or former student whose latest section is this one.
    student_ids = fields.One2many("school.student", "section_id", string="Students")
    student_count = fields.Integer(string="Students enrolled", compute="_compute_student_count", store=True)
    teacher_user_ids = fields.Many2many("res.users", "school_section_teacher_user_rel", "section_id", "user_id",
                                        string="Teacher logins", compute="_compute_teacher_user_ids", store=True,
                                        help="Users who may open this section: the class teacher and the subject teachers.")
    timetable_published = fields.Boolean(string="Timetable visible to parents", copy=False)
    slot_ids = fields.One2many("school.slot", "section_id", string="Timetable")
    active = fields.Boolean(default=True)

    sql_constraints(locals(),
                    ("uniq", "unique(grade_id, name, year_id)", "This section already exists for that class and year."),
                    ("capacity", "check(capacity >= 0)", "Seats cannot be negative."))

    @api.depends("name", "grade_id.name", "year_id.name")
    def _compute_display_name(self):
        for section in self:
            section.display_name = "%s %s (%s)" % (section.grade_id.name or "", section.name or "", section.year_id.name or "")

    @api.depends("student_ids.state", "student_ids.active")
    def _compute_student_count(self):
        for section in self:
            section.student_count = len(section.student_ids.filtered(lambda s: s.state == "active"))

    @api.depends("class_teacher_id.user_id", "allocation_ids.teacher_id.user_id")
    def _compute_teacher_user_ids(self):
        for section in self:
            section.teacher_user_ids = section.class_teacher_id.user_id | section.allocation_ids.teacher_id.user_id

    @api.model_create_multi
    def create(self, vals_list):
        sections = super().create(vals_list)
        for section in sections:
            if not section.allocation_ids and section.grade_id.subject_ids:
                section.allocation_ids = [Command.create({"subject_id": subject.id}) for subject in section.grade_id.subject_ids]
        return sections

    def _active_students(self):
        return self.student_ids.filtered(lambda s: s.state == "active").sorted(lambda s: s._roll_key())

    def action_number_students(self):
        """Give roll numbers 1, 2, 3... in alphabetical order."""
        self._school_require("group_school_office")
        for section in self:
            students = section.student_ids.filtered(lambda s: s.state == "active").sorted(lambda s: (s.name or "").lower())
            for number, student in enumerate(students, 1):
                student.roll_no = str(number)

    def action_open_students(self):
        self.ensure_one()
        return self._school_open(self.display_name, "school.student", [("section_id", "=", self.id)],
                                 {"default_section_id": self.id, "search_default_enrolled": 1}, view_mode="list,kanban,form")

    def action_open_timetable(self):
        self.ensure_one()
        return self._school_open(_("Timetable %s", self.display_name), "school.slot", [("section_id", "=", self.id)],
                                 {"default_section_id": self.id, "group_by": "day"}, view_mode="kanban,list,form")

    def action_toggle_timetable(self):
        self._school_require("group_school_office")
        for section in self:
            if not section.timetable_published and not section.slot_ids:
                raise UserError(_("Add lessons to the timetable of %s first.", section.display_name))
            section.timetable_published = not section.timetable_published


class SchoolAllocation(models.Model):
    _name = "school.allocation"
    _description = "Subject Teacher"
    _order = "section_id, subject_id"
    _check_company_auto = True

    section_id = fields.Many2one("school.section", string="Section", required=True, ondelete="cascade", index=True)
    subject_id = fields.Many2one("school.subject", string="Subject", required=True, ondelete="restrict", check_company=True)
    teacher_id = fields.Many2one("hr.employee", string="Teacher", check_company=True)
    company_id = fields.Many2one(related="section_id.company_id", store=True, index=True)

    sql_constraints(locals(), ("uniq", "unique(section_id, subject_id)", "Each subject can be listed once per section."))
