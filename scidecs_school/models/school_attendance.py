# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command

from .compat import sql_constraints

STATUS = [("present", "Present"), ("absent", "Absent"), ("late", "Late"), ("half", "Half day"), ("leave", "Approved leave")]


class SchoolAttendance(models.Model):
    _name = "school.attendance"
    _inherit = ["school.mixin", "mail.thread"]
    _description = "Attendance Register"
    _order = "date desc, section_id"

    date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    section_id = fields.Many2one("school.section", string="Section", required=True, index=True, ondelete="restrict",
                                 check_company=True)
    year_id = fields.Many2one(related="section_id.year_id", string="School year", store=True)
    line_ids = fields.One2many("school.attendance.line", "register_id", string="Students")
    state = fields.Selection([("draft", "Open"), ("done", "Submitted")], string="Status", default="draft", required=True, copy=False, tracking=True)
    total = fields.Integer(string="Students listed", compute="_compute_counts", store=True)
    absent = fields.Integer(compute="_compute_counts", store=True)
    rate = fields.Float(string="Attendance %", compute="_compute_counts", store=True, group_operator="avg")

    sql_constraints(locals(), ("uniq", "unique(section_id, date)", "The register of this section for that day already exists."))

    @api.depends("section_id", "date")
    def _compute_display_name(self):
        for register in self:
            register.display_name = "%s, %s" % (register.section_id.display_name or "", register.date or "")

    @api.depends("line_ids.status")
    def _compute_counts(self):
        for register in self:
            statuses = register.line_ids.mapped("status")
            counted = [s for s in statuses if s != "leave"]
            attended = sum({"present": 1, "late": 1, "half": 0.5}.get(s, 0) for s in counted)
            register.total = len(statuses)
            register.absent = statuses.count("absent")
            register.rate = 100.0 * attended / len(counted) if counted else 0.0

    @api.constrains("date", "section_id")
    def _check_date(self):
        today = fields.Date.context_today(self)
        for register in self:
            if register.date > today:
                raise ValidationError(_("Attendance cannot be taken for a future day."))
            year = register.section_id.year_id
            if not year.date_start <= register.date <= year.date_end:
                raise ValidationError(_("The date is outside the school year %s.", year.name))
            holiday = self.env["school.event"].sudo()._holiday_on(register.date, register.section_id)
            if holiday:
                raise ValidationError(_("%(date)s is a holiday: %(name)s.", date=register.date, name=holiday.name))

    @api.onchange("section_id")
    def _onchange_section(self):
        self.line_ids = [Command.clear()] + [Command.create({"student_id": s.id}) for s in self.section_id._active_students()]

    @api.model_create_multi
    def create(self, vals_list):
        registers = super().create(vals_list)
        for register in registers.filtered(lambda r: not r.line_ids):
            register.line_ids = [Command.create({"student_id": s.id}) for s in register.section_id._active_students()]
        return registers

    def write(self, vals):
        if {"section_id", "date"} & set(vals) and any(r.state == "done" for r in self):
            raise UserError(_("Reopen the register before changing it."))
        if vals.get("state") == "draft" and any(r.state == "done" for r in self):
            self._school_require("group_school_office")
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        if any(r.state == "done" for r in self):
            raise UserError(_("A submitted register cannot be deleted. Reopen it first."))

    def action_submit(self):
        for register in self:
            if not register.line_ids:
                raise UserError(_("There are no students in this register."))
            register.state = "done"

    def action_reopen(self):
        self.write({"state": "draft"})

    def action_notify_absent(self):
        """Write to the guardians of each absent child, one message per child and only about that child."""
        sent = 0
        for register in self:
            if register.state != "done":
                raise UserError(_("Submit the register first."))
            for line in register.line_ids.filtered(lambda l: l.status == "absent" and not l.notified):
                partners = line.student_id.sudo().portal_partner_ids.filtered("email")
                if not partners:
                    continue
                register.message_notify(
                    partner_ids=partners.ids, subject=_("%s was absent today", line.student_id.name)
                    if register.date == fields.Date.context_today(self) else _("%(name)s was absent on %(date)s",
                                                                            name=line.student_id.name, date=register.date),
                    body=Markup("<p>%s</p>") % _("%(name)s was marked absent on %(date)s. Please contact the school if you did "
                                                 "not expect this.", name=line.student_id.name, date=register.date))
                line.with_context(school_notified=True).notified = True
                sent += 1
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "type": "success" if sent else "warning",
            "message": _("Guardians of %s absent students were written to.", sent) if sent
            else _("No message sent: no new absences, or no guardian has an email address."),
            "next": {"type": "ir.actions.client", "tag": "soft_reload"}}}


class SchoolAttendanceLine(models.Model):
    _name = "school.attendance.line"
    _description = "Student Attendance"
    _order = "date desc, id"

    register_id = fields.Many2one("school.attendance", string="Register", required=True, ondelete="cascade", index=True)
    student_id = fields.Many2one("school.student", string="Student", required=True, ondelete="restrict", index=True)
    roll_no = fields.Char(related="student_id.roll_no", string="Roll no.")
    date = fields.Date(related="register_id.date", store=True, index=True)
    section_id = fields.Many2one(related="register_id.section_id", store=True, index=True)
    state = fields.Selection(related="register_id.state", string="Register status", store=True, index=True)
    company_id = fields.Many2one(related="register_id.company_id", store=True, index=True)
    status = fields.Selection(STATUS, required=True, default="present")
    remark = fields.Char()
    notified = fields.Boolean(string="Guardians told", readonly=True, copy=False)

    sql_constraints(locals(), ("uniq", "unique(register_id, student_id)", "Each student is listed once per register."))

    @api.depends("student_id", "date")
    def _compute_display_name(self):
        for line in self:
            line.display_name = "%s, %s" % (line.student_id.name or "", line.date or "")

    @api.constrains("student_id", "register_id")
    def _check_student(self):
        for line in self:
            enrolled = line.student_id.sudo().enrolment_ids.section_id | line.student_id.section_id
            if line.register_id.section_id not in enrolled:
                raise ValidationError(_("%(student)s is not in %(section)s.", student=line.student_id.name,
                                        section=line.register_id.section_id.display_name))

    def _check_open(self):
        if any(line.register_id.state == "done" for line in self):
            raise UserError(_("The register is submitted. Ask the school office to reopen it."))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_open()
        return lines

    def write(self, vals):
        if {"status", "remark", "student_id", "register_id"} & set(vals):
            self._check_open()
        if "notified" in vals and not self.env.context.get("school_notified") and not self.env.su:
            vals = {k: v for k, v in vals.items() if k != "notified"}
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_done(self):
        self._check_open()
