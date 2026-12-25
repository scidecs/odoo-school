# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .compat import sql_constraints
from .school_mixin import GENDERS, OFFICE, RELATIONS, STAFF, TEACHER


class SchoolGuardian(models.Model):
    """A parent or guardian. One record serves all of their children, and one contact holds their details."""
    _name = "school.guardian"
    _inherit = ["school.mixin"]
    _inherits = {"res.partner": "partner_id"}
    _description = "Parent or Guardian"
    _order = "id desc"

    partner_id = fields.Many2one("res.partner", string="Contact record", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one("res.company", string="School", required=True, index=True,
                                 default=lambda self: self.env.company)
    occupation = fields.Char()
    link_ids = fields.One2many("school.student.guardian", "guardian_id", string="Children")
    child_names = fields.Char(string="Children names", compute="_compute_child_names")
    has_portal_user = fields.Boolean(string="Has portal login", compute="_compute_has_portal_user", compute_sudo=True)

    sql_constraints(locals(), ("partner_uniq", "unique(partner_id, company_id)", "This contact is already a guardian."))

    @api.depends("link_ids.student_id.name")
    def _compute_child_names(self):
        for guardian in self:
            guardian.child_names = ", ".join(guardian.link_ids.student_id.mapped("name"))

    @api.depends("partner_id.user_ids.active")
    def _compute_has_portal_user(self):
        for guardian in self:
            guardian.has_portal_user = bool(guardian.partner_id.user_ids.filtered("active"))

    @api.model_create_multi
    def create(self, vals_list):
        new = [not vals.get("partner_id") for vals in vals_list]
        guardians = super().create(vals_list)
        for guardian, is_new in zip(guardians, new):
            if is_new:
                guardian.partner_id.company_id = guardian.company_id
        return guardians

    def action_portal_access(self):
        """Odoo's own portal invitation, for the contacts of these guardians."""
        self._school_require("group_school_office")
        missing = self.filtered(lambda g: not g.email)
        if missing:
            raise UserError(_("Enter an email address for %s first.", ", ".join(missing.mapped("name"))))
        return self.env["portal.wizard"].with_context(
            active_model="res.partner", active_ids=self.partner_id.ids).action_open_wizard()


class SchoolStudentGuardian(models.Model):
    _name = "school.student.guardian"
    _description = "Student's Guardian"
    _order = "is_primary desc, id"

    student_id = fields.Many2one("school.student", string="Student", required=True, ondelete="cascade", index=True)
    guardian_id = fields.Many2one("school.guardian", string="Guardian", required=True, ondelete="restrict", index=True)
    relation = fields.Selection(RELATIONS, required=True, default="mother")
    is_primary = fields.Boolean(string="Main contact", help="Fees are billed to the main contact.")
    portal_access = fields.Boolean(string="May see this child", default=True,
                                   help="Untick to hide this child from the guardian's portal at once.")
    phone = fields.Char(related="guardian_id.partner_id.phone")
    email = fields.Char(related="guardian_id.partner_id.email")
    company_id = fields.Many2one(related="student_id.company_id", store=True, index=True)

    sql_constraints(locals(), ("uniq", "unique(student_id, guardian_id)", "This guardian is already linked to the student."))

    @api.constrains("is_primary", "student_id")
    def _check_primary(self):
        for link in self:
            if link.is_primary and self.search_count(
                    [("id", "!=", link.id), ("student_id", "=", link.student_id.id), ("is_primary", "=", True)]):
                raise ValidationError(_("%s can have only one main contact.", link.student_id.name))

    @api.constrains("guardian_id", "student_id")
    def _check_same_school(self):
        for link in self:
            if link.guardian_id.company_id != link.student_id.company_id:
                raise ValidationError(_("The guardian and the student must belong to the same school."))


class SchoolStudent(models.Model):
    _name = "school.student"
    _inherit = ["school.mixin", "mail.thread", "mail.activity.mixin"]
    _description = "Student"
    _rec_names_search = ["name", "admission_no"]
    _order = "name, id"

    name = fields.Char(required=True, tracking=True)
    image_1920 = fields.Image(string="Photo", max_width=1024, max_height=1024)
    image_128 = fields.Image(string="Small photo", related="image_1920", max_width=128, max_height=128, store=True)
    admission_no = fields.Char(string="Admission no.", copy=False, index=True, tracking=True,
                               help="Left empty, the next number is used.")
    roll_no = fields.Char(string="Roll no.", copy=False)
    gender = fields.Selection(GENDERS)
    date_of_birth = fields.Date(string="Date of birth")
    admission_date = fields.Date(string="Admission date", default=fields.Date.context_today)
    section_id = fields.Many2one("school.section", string="Section", index=True, tracking=True, check_company=True,
                                 ondelete="restrict")
    grade_id = fields.Many2one(related="section_id.grade_id", string="Class", store=True, index=True)
    year_id = fields.Many2one(related="section_id.year_id", string="School year", store=True, index=True)
    section_name = fields.Char(related="section_id.display_name", string="Class and section")
    class_teacher_name = fields.Char(related="section_id.class_teacher_id.name", string="Class teacher")
    state = fields.Selection([("active", "Enrolled"), ("left", "Left"), ("graduated", "Completed school")], string="Status",
                             default="active", required=True, tracking=True, copy=False)
    active = fields.Boolean(default=True)

    previous_school = fields.Char(string="Previous school", groups=STAFF)
    blood_group = fields.Selection([(g, g) for g in ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")], string="Blood group", groups=TEACHER)
    medical_alert = fields.Text(string="Medical alert", groups=TEACHER,
                                help="Allergies and what to do in an emergency. Visible to the student's teachers.")
    note = fields.Text(string="Office notes", groups=OFFICE, help="Visible to the school office only.")

    guardian_link_ids = fields.One2many("school.student.guardian", "student_id", string="Parents and guardians", groups=STAFF)
    portal_partner_ids = fields.Many2many("res.partner", "school_student_portal_partner_rel", "student_id", "partner_id",
                                          string="Portal contacts", compute="_compute_portal_partner_ids", store=True, groups=STAFF)
    enrolment_ids = fields.One2many("school.enrolment", "student_id", string="Class history", groups=STAFF)
    document_ids = fields.One2many("school.document", "student_id", string="Documents", groups=OFFICE)
    attendance_rate = fields.Float(string="Attendance %", compute="_compute_attendance_rate", compute_sudo=True,
                                   help="This school year, from submitted registers. Late counts as present, half day as half; "
                                        "approved leave is left out.")
    fees_due = fields.Monetary(string="Fees due", compute="_compute_fees_due", compute_sudo=True,
                               groups="scidecs_school.group_school_fees")
    currency_id = fields.Many2one(related="company_id.currency_id")

    sql_constraints(locals(),
                    ("admission_uniq", "unique(admission_no, company_id)", "This admission number is already used."))

    @api.depends("name", "admission_no")
    def _compute_display_name(self):
        for student in self:
            student.display_name = "%s [%s]" % (student.name, student.admission_no) if student.admission_no else student.name

    @api.depends("guardian_link_ids.portal_access", "guardian_link_ids.guardian_id.partner_id")
    def _compute_portal_partner_ids(self):
        for student in self:
            student.portal_partner_ids = student.guardian_link_ids.filtered("portal_access").guardian_id.partner_id

    def _compute_attendance_rate(self):
        for student in self:
            student.attendance_rate = student._attendance_summary(student.year_id.date_start, student.year_id.date_end)["rate"]

    def _compute_fees_due(self):
        for student in self:
            student.fees_due = student._open_fees()

    def _open_fees(self):
        """Unpaid posted invoices of the student, in company currency."""
        self.ensure_one()
        moves = self.env["account.move"].sudo().search(
            [("school_student_id", "=", self.id), ("state", "=", "posted"), ("company_id", "=", self.company_id.id)])
        return sum(moves.mapped("amount_residual_signed"))

    def _attendance_summary(self, date_from=None, date_to=None):
        self.ensure_one()
        domain = [("student_id", "=", self.id), ("state", "=", "done")]
        if date_from:
            domain.append(("date", ">=", date_from))
        if date_to:
            domain.append(("date", "<=", date_to))
        counts = dict.fromkeys(("present", "late", "half", "absent", "leave"), 0)
        for status, count in self.env["school.attendance.line"]._read_group(domain, ["status"], ["__count"]):
            counts[status] = count
        days = sum(counts.values()) - counts["leave"]
        attended = counts["present"] + counts["late"] + counts["half"] / 2
        return dict(counts, days=days, rate=round(100.0 * attended / days, 1) if days else 0.0)

    def _roll_key(self):
        """Sort 2 before 10, and students without a roll number last."""
        match = re.match(r"\d+", self.roll_no or "")
        return (int(match.group()) if match else 10 ** 9, self.roll_no or "", (self.name or "").lower())

    def _main_guardian(self):
        self.ensure_one()
        links = self.sudo().guardian_link_ids
        return (links.filtered("is_primary") or links)[:1].guardian_id

    # ------------------------------------------------------------------ rules
    @api.constrains("section_id", "state", "active")
    def _check_seats(self):
        for section in self.filtered(lambda s: s.state == "active").section_id:
            used = self.sudo().search_count([("section_id", "=", section.id), ("state", "=", "active")])
            if section.capacity and used > section.capacity:
                raise ValidationError(_("%(section)s is full: it has %(seats)s seats.",
                                        section=section.display_name, seats=section.capacity))

    @api.constrains("date_of_birth")
    def _check_birth(self):
        today = fields.Date.context_today(self)
        if any(s.date_of_birth and s.date_of_birth >= today for s in self):
            raise ValidationError(_("The date of birth must be in the past."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("admission_no"):
                company = self.env["res.company"].browse(vals.get("company_id") or self.env.company.id)
                vals["admission_no"] = self.env["ir.sequence"].with_company(company).next_by_code("school.student")
        students = super().create(vals_list)
        students._sync_enrolment()
        return students

    def write(self, vals):
        res = super().write(vals)
        if "section_id" in vals or "roll_no" in vals:
            self._sync_enrolment()
        return res

    def _sync_enrolment(self):
        """Keep one class-history line per school year."""
        Enrolment = self.env["school.enrolment"].sudo()
        for student in self.filtered("section_id"):
            line = Enrolment.search([("student_id", "=", student.id), ("year_id", "=", student.section_id.year_id.id)], limit=1)
            vals = {"section_id": student.section_id.id, "roll_no": student.roll_no}
            if line:
                line.write(vals)
            else:
                Enrolment.create(dict(vals, student_id=student.id))

    # ------------------------------------------------------------------ buttons
    def action_open_attendance(self):
        self.ensure_one()
        return self._school_open(_("Attendance of %s", self.name), "school.attendance.line",
                                 [("student_id", "=", self.id)], view_mode="list,pivot")

    def action_open_cards(self):
        self.ensure_one()
        return self._school_open(_("Report cards of %s", self.name), "school.report.card", [("student_id", "=", self.id)])

    def action_open_invoices(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("scidecs_school.action_school_invoice")
        action.update(domain=[("school_student_id", "=", self.id)], context={}, display_name=_("Invoices of %s", self.name))
        return action

    def action_charge(self):
        return self._school_open(_("Charge a fee"), "school.fee.charge", view_mode="form", target="new",
                                 context={"default_student_ids": self.ids})


class SchoolEnrolment(models.Model):
    _name = "school.enrolment"
    _description = "Class History"
    _order = "year_id desc"

    student_id = fields.Many2one("school.student", string="Student", required=True, ondelete="cascade", index=True)
    section_id = fields.Many2one("school.section", string="Section", required=True, ondelete="restrict", index=True)
    year_id = fields.Many2one(related="section_id.year_id", string="School year", store=True, index=True)
    roll_no = fields.Char(string="Roll no.")
    result = fields.Selection([("current", "In class"), ("promoted", "Promoted"), ("repeat", "Repeats the class"),
                               ("left", "Left"), ("graduated", "Completed school")], default="current", required=True)
    company_id = fields.Many2one(related="student_id.company_id", store=True, index=True)

    sql_constraints(locals(), ("uniq", "unique(student_id, year_id)", "A student has one class per school year."))


class SchoolDocument(models.Model):
    _name = "school.document"
    _description = "Student Document"
    _order = "id"

    name = fields.Selection([("birth", "Birth certificate"), ("previous", "Previous school report"),
                             ("transfer", "Transfer certificate from the previous school"), ("photo", "Photograph"),
                             ("medical", "Medical or vaccination record"), ("address", "Proof of address"),
                             ("other", "Other")], string="Document", required=True, default="birth")
    description = fields.Char()
    file = fields.Binary(attachment=True)
    filename = fields.Char()
    state = fields.Selection([("missing", "To collect"), ("received", "Received"), ("verified", "Checked")], string="Status",
                             default="missing", required=True)
    student_id = fields.Many2one("school.student", string="Student", ondelete="cascade", index=True)
    admission_id = fields.Many2one("school.admission", string="Application", ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company", compute="_compute_company_id", store=True, index=True)

    @api.depends("student_id.company_id", "admission_id.company_id")
    def _compute_company_id(self):
        for document in self:
            document.company_id = document.student_id.company_id or document.admission_id.company_id

    @api.onchange("file")
    def _onchange_file(self):
        if self.file and self.state == "missing":
            self.state = "received"
