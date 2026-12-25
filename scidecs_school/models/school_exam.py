# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .compat import sql_constraints


class SchoolGradeScale(models.Model):
    _name = "school.grade.scale"
    _inherit = ["school.mixin"]
    _description = "Grading Scale"
    _order = "name"

    name = fields.Char(required=True)
    line_ids = fields.One2many("school.grade.scale.line", "scale_id", string="Grades", copy=True)

    def _grade_for(self, percentage):
        """Highest band whose lower limit is reached. Rounded first, so 79.996 % is treated as 80 %."""
        self.ensure_one()
        value = round(percentage, 2)
        return self.line_ids.sorted("min_percent", reverse=True).filtered(lambda l: value >= l.min_percent)[:1].name or ""

    @api.constrains("line_ids")
    def _check_lines(self):
        for scale in self:
            limits = scale.line_ids.mapped("min_percent")
            if len(limits) != len(set(limits)):
                raise ValidationError(_("Two grades of the scale start at the same percentage."))
            if limits and min(limits) > 0:
                raise ValidationError(_("The lowest grade must start at 0 %, so that every result gets a grade."))


class SchoolGradeScaleLine(models.Model):
    _name = "school.grade.scale.line"
    _description = "Grade"
    _order = "min_percent desc"

    scale_id = fields.Many2one("school.grade.scale", required=True, ondelete="cascade", index=True)
    name = fields.Char(string="Grade", required=True)
    min_percent = fields.Float(string="From %", required=True)
    description = fields.Char()
    company_id = fields.Many2one(related="scale_id.company_id", store=True, index=True)

    sql_constraints(locals(), ("range", "check(min_percent >= 0 and min_percent <= 100)", "A grade starts between 0 and 100 %."))


class SchoolExam(models.Model):
    _name = "school.exam"
    _inherit = ["school.mixin", "mail.thread"]
    _description = "Exam"
    _order = "date_start desc, id desc"

    name = fields.Char(required=True, tracking=True)
    year_id = fields.Many2one("school.year", string="School year", required=True, check_company=True,
                              default=lambda self: self.env["school.year"]._current())
    term_id = fields.Many2one("school.term", string="Term", domain="[('year_id', '=', year_id)]")
    grade_id = fields.Many2one("school.grade", string="Class", required=True, check_company=True)
    section_ids = fields.Many2many("school.section", string="Sections", check_company=True,
                                   domain="[('grade_id', '=', grade_id), ('year_id', '=', year_id)]")
    scale_id = fields.Many2one("school.grade.scale", string="Grading scale", required=True, check_company=True,
                               default=lambda self: self.env["school.grade.scale"].search(
                                   [("company_id", "=", self.env.company.id)], limit=1))
    date_start = fields.Date(string="From", required=True, default=fields.Date.context_today)
    date_end = fields.Date(string="To", required=True, default=fields.Date.context_today)
    show_rank = fields.Boolean(string="Show rank on report cards")
    paper_ids = fields.One2many("school.exam.paper", "exam_id", string="Papers", copy=True)
    mark_ids = fields.One2many("school.mark", "exam_id", string="Marks")
    card_ids = fields.One2many("school.report.card", "exam_id", string="Report cards")
    state = fields.Selection([("draft", "Planned"), ("marks", "Marks entry"), ("published", "Published")], string="Status",
                             default="draft", required=True, tracking=True, copy=False)
    mark_count = fields.Integer(string="Marks to enter", compute="_compute_progress")
    pending_count = fields.Integer(string="Still missing", compute="_compute_progress")

    sql_constraints(locals(), ("dates", "check(date_end >= date_start)", "The exam cannot end before it starts."))

    @api.depends("mark_ids.status")
    def _compute_progress(self):
        for exam in self:
            exam.mark_count = len(exam.mark_ids)
            exam.pending_count = len(exam.mark_ids.filtered(lambda m: m.status == "pending"))

    @api.constrains("section_ids", "grade_id", "year_id", "term_id")
    def _check_sections(self):
        for exam in self:
            if any(s.grade_id != exam.grade_id or s.year_id != exam.year_id for s in exam.section_ids):
                raise ValidationError(_("The sections must belong to the class and school year of the exam."))
            if exam.term_id and exam.term_id.year_id != exam.year_id:
                raise ValidationError(_("The term must belong to the school year of the exam."))

    @api.onchange("grade_id", "year_id")
    def _onchange_grade(self):
        self.section_ids = self.env["school.section"].search(
            [("grade_id", "=", self.grade_id.id), ("year_id", "=", self.year_id.id)]) if self.grade_id else False

    def write(self, vals):
        if vals.get("state") and any(e.state != vals["state"] for e in self):
            if "published" in [vals["state"], *self.mapped("state")]:
                self._school_require("group_school_manager")
            if vals["state"] == "published" and not self.env.context.get("school_publish"):
                raise UserError(_("Use the Publish button."))
        if {"scale_id", "paper_ids", "section_ids", "grade_id", "year_id"} & set(vals) and "published" in self.mapped("state"):
            raise UserError(_("Take the results back before changing a published exam."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_started(self):
        if any(e.state != "draft" for e in self):
            raise UserError(_("Only a planned exam can be deleted."))

    def action_add_papers(self):
        """One paper for every subject taught in the sections."""
        for exam in self:
            subjects = exam.section_ids.allocation_ids.subject_id or exam.grade_id.subject_ids
            for subject in subjects - exam.paper_ids.subject_id:
                self.env["school.exam.paper"].create({"exam_id": exam.id, "subject_id": subject.id})

    def action_open_marks_entry(self):
        """Create the missing mark lines and open marks entry. Safe to repeat after a late admission."""
        self._school_require("group_school_office")
        for exam in self:
            if exam.state == "published":
                raise UserError(_("The results are already published."))
            if not exam.paper_ids or not exam.section_ids:
                raise UserError(_("Add the sections and the papers first."))
            existing = {(m.paper_id.id, m.student_id.id) for m in exam.mark_ids}
            vals = []
            for section in exam.section_ids:
                taught = section.allocation_ids.subject_id
                for paper in exam.paper_ids:
                    if taught and paper.subject_id not in taught:
                        continue
                    vals += [{"paper_id": paper.id, "student_id": student.id, "section_id": section.id}
                             for student in section._active_students() if (paper.id, student.id) not in existing]
            if not vals and not existing:
                raise UserError(_("There are no enrolled students in these sections."))
            exam.state = "marks"
            self.env["school.mark"].create(vals)
        return self.action_view_marks()

    def action_view_marks(self):
        self.ensure_one()
        return self._school_open(_("Marks: %s", self.name), "school.mark", [("exam_id", "=", self.id)],
                                 {"search_default_group_section": 1, "search_default_group_subject": 1})

    def action_view_cards(self):
        self.ensure_one()
        return self._school_open(_("Report cards: %s", self.name), "school.report.card", [("exam_id", "=", self.id)])

    def action_make_cards(self):
        """Work out totals, grades and ranks. Remarks already written on a card are kept."""
        self._school_require("group_school_office")
        Card = self.env["school.report.card"]
        for exam in self:
            if exam.state != "marks":
                raise UserError(_("Report cards are made while marks are being entered."))
            for (student, section), marks in exam.mark_ids.grouped(lambda m: (m.student_id, m.section_id)).items():
                card = exam.card_ids.filtered(lambda c: c.student_id == student)
                vals = exam._card_values(student, marks)
                if card:
                    card.write(vals)
                else:
                    Card.create(dict(vals, exam_id=exam.id, student_id=student.id, section_id=section.id))
            for section, cards in exam.card_ids.grouped("section_id").items():
                ordered = sorted(cards.mapped("percentage"), reverse=True)
                for card in cards:
                    card.rank = ordered.index(card.percentage) + 1
        return self.action_view_cards()

    def _card_values(self, student, marks):
        self.ensure_one()
        counted = marks.filtered(lambda m: m.status in ("present", "absent"))
        total, maximum = sum(counted.mapped("marks")), sum(counted.mapped("max_marks"))
        percentage = round(100.0 * total / maximum, 2) if maximum else 0.0
        period = self.term_id or self.year_id
        summary = student.sudo()._attendance_summary(period.date_start, min(period.date_end, max(self.date_end, period.date_start)))
        return {"total": total, "maximum": maximum, "percentage": percentage,
                "grade": self.scale_id._grade_for(percentage) if maximum else "",
                "result": "pass" if counted and all(m.passed for m in counted) else "fail" if counted else "none",
                "attendance_rate": summary["rate"], "attendance_days": summary["days"]}

    def action_publish(self):
        """Lock the marks and show the report cards to parents."""
        self._school_require("group_school_manager")
        for exam in self:
            if exam.pending_count:
                raise UserError(_("%s marks are still missing. Enter them, or set them to absent or exempt.", exam.pending_count))
            exam.action_make_cards()
            exam.with_context(school_publish=True).state = "published"

    def action_unpublish(self):
        self.write({"state": "marks"})


class SchoolExamPaper(models.Model):
    _name = "school.exam.paper"
    _description = "Exam Paper"
    _order = "date, time_start, id"

    exam_id = fields.Many2one("school.exam", string="Exam", required=True, ondelete="cascade", index=True)
    subject_id = fields.Many2one("school.subject", string="Subject", required=True, ondelete="restrict")
    date = fields.Date()
    time_start = fields.Float(string="Starts")
    time_end = fields.Float(string="Ends")
    room_id = fields.Many2one("school.room", string="Room")
    max_marks = fields.Float(string="Maximum", required=True, default=100)
    pass_marks = fields.Float(string="To pass", required=True, default=35)
    company_id = fields.Many2one(related="exam_id.company_id", store=True, index=True)

    sql_constraints(locals(),
                    ("uniq", "unique(exam_id, subject_id)", "Each subject has one paper per exam."),
                    ("marks", "check(max_marks > 0 and pass_marks >= 0 and pass_marks <= max_marks)",
                     "The maximum must be above zero and the pass mark cannot exceed it."))

    @api.depends("exam_id.name", "subject_id.name")
    def _compute_display_name(self):
        for paper in self:
            paper.display_name = "%s, %s" % (paper.subject_id.name or "", paper.exam_id.name or "")

    @api.constrains("max_marks")
    def _check_entered(self):
        if any(mark.marks > mark.paper_id.max_marks for mark in self.env["school.mark"].sudo().search([("paper_id", "in", self.ids)])):
            raise ValidationError(_("Some marks already entered are above the new maximum."))

    def write(self, vals):
        if "published" in self.exam_id.mapped("state"):
            raise UserError(_("Take the results back before changing a published exam."))
        return super().write(vals)


class SchoolMark(models.Model):
    _name = "school.mark"
    _description = "Marks"
    _order = "exam_id desc, section_id, paper_id, student_name, id"

    paper_id = fields.Many2one("school.exam.paper", string="Paper", required=True, ondelete="cascade", index=True)
    exam_id = fields.Many2one(related="paper_id.exam_id", store=True, index=True)
    exam_state = fields.Selection(related="paper_id.exam_id.state", string="Exam status", store=True)
    subject_id = fields.Many2one(related="paper_id.subject_id", store=True, index=True)
    subject_name = fields.Char(related="paper_id.subject_id.name", string="Subject name")
    student_id = fields.Many2one("school.student", string="Student", required=True, ondelete="restrict", index=True)
    student_name = fields.Char(related="student_id.name", store=True, string="Student name")
    roll_no = fields.Char(related="student_id.roll_no", string="Roll no.")
    section_id = fields.Many2one("school.section", string="Section", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="paper_id.company_id", store=True, index=True)
    teacher_user_id = fields.Many2one("res.users", string="Subject teacher", compute="_compute_teacher_user_id", store=True, index=True)
    marks = fields.Float(group_operator="avg")
    max_marks = fields.Float(related="paper_id.max_marks", string="Maximum", group_operator=None)
    status = fields.Selection([("pending", "To enter"), ("present", "Entered"), ("absent", "Absent"), ("exempt", "Exempt")],
                              default="pending", required=True)
    percentage = fields.Float(string="%", compute="_compute_result", store=True, group_operator="avg")
    grade = fields.Char(compute="_compute_result", store=True)
    passed = fields.Boolean(compute="_compute_result", store=True)
    remark = fields.Char()

    sql_constraints(locals(), ("uniq", "unique(paper_id, student_id)", "Each student has one line per paper."))

    @api.depends("student_id", "subject_id")
    def _compute_display_name(self):
        for mark in self:
            mark.display_name = "%s, %s" % (mark.student_id.name or "", mark.subject_id.name or "")

    @api.depends("section_id.allocation_ids.teacher_id.user_id", "section_id.allocation_ids.subject_id", "paper_id.subject_id")
    def _compute_teacher_user_id(self):
        for mark in self:
            mark.teacher_user_id = mark.section_id.allocation_ids.filtered(
                lambda a: a.subject_id == mark.paper_id.subject_id).teacher_id.user_id[:1]

    @api.depends("marks", "status", "paper_id.max_marks", "paper_id.pass_marks", "paper_id.exam_id.scale_id.line_ids.min_percent",
                 "paper_id.exam_id.scale_id.line_ids.name")
    def _compute_result(self):
        for mark in self:
            paper = mark.paper_id
            entered = mark.status == "present" and paper.max_marks
            mark.percentage = 100.0 * mark.marks / paper.max_marks if entered else 0.0
            mark.grade = paper.exam_id.scale_id._grade_for(mark.percentage) if entered and paper.exam_id.scale_id else ""
            mark.passed = bool(entered) and mark.marks >= paper.pass_marks

    @api.constrains("marks", "status", "paper_id")
    def _check_marks(self):
        for mark in self:
            if not 0 <= mark.marks <= mark.paper_id.max_marks:
                raise ValidationError(_("%(student)s, %(subject)s: marks must be between 0 and %(maximum)g.",
                                        student=mark.student_id.name, subject=mark.subject_id.name, maximum=mark.paper_id.max_marks))
            if mark.status in ("absent", "exempt") and mark.marks:
                raise ValidationError(_("%s: an absent or exempt student has no marks.", mark.student_id.name))

    @api.onchange("marks")
    def _onchange_marks(self):
        if self.marks and self.status != "present":
            self.status = "present"

    @api.onchange("status")
    def _onchange_status(self):
        if self.status in ("absent", "exempt", "pending"):
            self.marks = 0

    @api.model_create_multi
    def create(self, vals_list):
        marks = super().create(vals_list)
        if any(m.exam_id.state != "marks" for m in marks):
            raise UserError(_("Marks can only be entered while the exam is open for marks entry."))
        return marks

    def write(self, vals):
        entry = {"marks", "status", "remark"}
        if entry & set(vals) and any(m.exam_id.state != "marks" for m in self):
            raise UserError(_("These results are published. Take them back before changing marks."))
        if set(vals) - entry and not self._school_office():
            raise UserError(_("Teachers can change marks, status and remarks only."))
        if vals.get("marks") and "status" not in vals:
            vals = dict(vals, status="present")
        return super().write(vals)

    def _school_office(self):
        return self.env.su or self.env.user.has_group("scidecs_school.group_school_office")

    @api.ondelete(at_uninstall=False)
    def _unlink_except_published(self):
        if any(m.exam_id.state == "published" for m in self):
            raise UserError(_("These results are published. Take them back before changing marks."))


class SchoolReportCard(models.Model):
    _name = "school.report.card"
    _description = "Report Card"
    _order = "exam_id desc, section_id, student_name"

    exam_id = fields.Many2one("school.exam", string="Exam", required=True, ondelete="cascade", index=True, readonly=True)
    exam_name = fields.Char(related="exam_id.name", string="Exam name")
    year_name = fields.Char(related="exam_id.year_id.name", string="Year name")
    exam_state = fields.Selection(related="exam_id.state", string="Exam status", store=True)
    company_id = fields.Many2one(related="exam_id.company_id", store=True, index=True)
    student_id = fields.Many2one("school.student", string="Student", required=True, ondelete="restrict", index=True, readonly=True)
    student_name = fields.Char(related="student_id.name", store=True, string="Student name")
    section_id = fields.Many2one("school.section", string="Section", required=True, ondelete="restrict", readonly=True)
    section_name = fields.Char(related="section_id.display_name", string="Section name")
    show_rank = fields.Boolean(related="exam_id.show_rank")
    total = fields.Float(readonly=True, group_operator=None)
    maximum = fields.Float(readonly=True, group_operator=None)
    percentage = fields.Float(string="%", readonly=True, group_operator="avg")
    grade = fields.Char(readonly=True)
    result = fields.Selection([("pass", "Pass"), ("fail", "Below pass mark"), ("none", "No result")], readonly=True)
    # Staff only: parents see it on the card when the exam shows ranks.
    rank = fields.Integer(readonly=True, group_operator=None, groups="base.group_user")
    attendance_rate = fields.Float(string="Attendance %", readonly=True, group_operator="avg")
    attendance_days = fields.Integer(string="Days counted", readonly=True, group_operator=None)
    teacher_remark = fields.Text(string="Class teacher's remark")
    head_remark = fields.Text(string="Head teacher's remark")

    sql_constraints(locals(), ("uniq", "unique(exam_id, student_id)", "Each student has one report card per exam."))

    @api.depends("student_id", "exam_id")
    def _compute_display_name(self):
        for card in self:
            card.display_name = "%s, %s" % (card.student_name or "", card.exam_name or "")

    def write(self, vals):
        if any(c.exam_id.state == "published" for c in self):
            raise UserError(_("The report card is published. Take the results back before changing it."))
        if set(vals) - {"teacher_remark"} and not (self.env.su or self.env.user.has_group("scidecs_school.group_school_office")):
            raise UserError(_("Class teachers can change their own remark only."))
        return super().write(vals)

    def _marks(self):
        self.ensure_one()
        return self.env["school.mark"].search([("exam_id", "=", self.exam_id.id), ("student_id", "=", self.student_id.id)],
                                              order="paper_id").sorted(lambda m: (m.sudo().subject_id.sequence, m.subject_name or ""))
