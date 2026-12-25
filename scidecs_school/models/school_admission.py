# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command

from .school_mixin import GENDERS, RELATIONS

STATES = [("enquiry", "Enquiry"), ("applied", "Applied"), ("offered", "Seat offered"),
          ("enrolled", "Enrolled"), ("lost", "Closed")]


class SchoolAdmission(models.Model):
    """One record from the first phone call to the student record."""
    _name = "school.admission"
    _inherit = ["school.mixin", "mail.thread", "mail.activity.mixin"]
    _description = "Admission"
    _order = "id desc"

    name = fields.Char(string="Child's name", required=True, tracking=True)
    reference = fields.Char(readonly=True, copy=False)
    state = fields.Selection(STATES, string="Status", default="enquiry", required=True, tracking=True, copy=False,
                             group_expand=lambda self, states, domain, order=None: [key for key, _label in STATES])
    gender = fields.Selection(GENDERS)
    date_of_birth = fields.Date(string="Date of birth")
    image_1920 = fields.Image(string="Photo", max_width=1024, max_height=1024)
    year_id = fields.Many2one("school.year", string="School year", required=True, check_company=True, tracking=True,
                              default=lambda self: self.env["school.year"]._current())
    grade_id = fields.Many2one("school.grade", string="Class wanted", required=True, check_company=True, tracking=True)
    section_id = fields.Many2one("school.section", string="Section offered", check_company=True,
                                 domain="[('grade_id', '=', grade_id), ('year_id', '=', year_id)]")
    source = fields.Selection([("visit", "Visit"), ("phone", "Phone"), ("web", "Website"), ("referral", "Referral"),
                               ("ad", "Advertisement"), ("event", "Event"), ("other", "Other")], default="visit")
    user_id = fields.Many2one("res.users", string="Handled by", default=lambda self: self.env.user, tracking=True,
                              domain="[('share', '=', False)]")
    previous_school = fields.Char(string="Previous school")
    medical_alert = fields.Text(string="Medical alert")
    test_score = fields.Float(string="Entrance test score")

    guardian_id = fields.Many2one("school.guardian", string="Existing guardian", check_company=True,
                                  help="Choose this when the family already has a child at the school.")
    guardian_name = fields.Char(string="Guardian's name")
    guardian_relation = fields.Selection(RELATIONS, string="Relation", default="mother", required=True)
    guardian_phone = fields.Char(string="Phone")
    guardian_email = fields.Char(string="Email")
    guardian_street = fields.Char(string="Address")
    guardian_city = fields.Char(string="City")

    document_ids = fields.One2many("school.document", "admission_id", string="Documents")
    lost_reason = fields.Char(string="Lost reason", tracking=True)
    student_id = fields.Many2one("school.student", string="Student", readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            company = self.env["res.company"].browse(vals.get("company_id") or self.env.company.id)
            vals["reference"] = self.env["ir.sequence"].with_company(company).next_by_code("school.admission")
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("state") == "enrolled" and not self.env.context.get("school_enrol"):
            raise UserError(_("Use the Enrol button: it creates the student record."))
        if "state" in vals and any(a.state == "enrolled" for a in self):
            raise UserError(_("This child is already enrolled."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_enrolled(self):
        if any(a.student_id for a in self):
            raise UserError(_("An admission that led to a student cannot be deleted."))

    @api.constrains("section_id", "grade_id", "year_id")
    def _check_section(self):
        for rec in self.filtered("section_id"):
            if rec.section_id.grade_id != rec.grade_id or rec.section_id.year_id != rec.year_id:
                raise ValidationError(_("The section offered must belong to the class and school year of the application."))

    @api.onchange("grade_id", "year_id")
    def _onchange_grade(self):
        if self.section_id and (self.section_id.grade_id != self.grade_id or self.section_id.year_id != self.year_id):
            self.section_id = False

    def _same_guardian(self):
        """A guardian of this school who already uses the email address on the form."""
        self.ensure_one()
        email = (self.guardian_email or "").strip()
        if self.guardian_id or not email:
            return self.env["school.guardian"]
        return self.env["school.guardian"].search(
            [("company_id", "=", self.company_id.id), ("email", "=ilike", email.replace("%", r"\%").replace("_", r"\_"))], limit=1)

    @api.onchange("guardian_email")
    def _onchange_guardian_email(self):
        match = self._same_guardian()
        if match:
            return {"warning": {"title": _("Guardian already known"), "message": _(
                "%(name)s already uses this email address (children: %(children)s). If it is the same person, "
                "choose them under Existing guardian.", name=match.name, children=match.child_names or _("none"))}}

    def action_apply(self):
        for rec in self:
            if not rec.document_ids:
                rec.document_ids = [Command.create({"name": key}) for key in ("birth", "previous", "photo")]
            rec.state = "applied"

    def action_offer(self):
        for rec in self:
            if not rec.section_id:
                raise UserError(_("Choose the section offered to %s first.", rec.name))
            rec.state = "offered"

    def action_reopen(self):
        self.write({"state": "enquiry", "lost_reason": False})

    def action_close(self):
        self.write({"state": "lost"})

    def action_enrol(self):
        """Create the student, link or create the guardian and hand over the documents."""
        self._school_require("group_school_office")
        for rec in self:
            if rec.student_id:
                raise UserError(_("%s is already enrolled.", rec.name))
            if not rec.section_id:
                raise UserError(_("Choose the section offered to %s first.", rec.name))
            guardian = rec.guardian_id
            if not guardian:
                if not rec.guardian_name:
                    raise UserError(_("Enter the guardian's name or choose an existing guardian."))
                match = rec._same_guardian()
                if match:
                    raise UserError(_("%(name)s already uses the email %(email)s. Choose them under Existing guardian, "
                                      "or correct the email address.", name=match.name, email=rec.guardian_email))
                guardian = self.env["school.guardian"].create({
                    "name": rec.guardian_name, "phone": rec.guardian_phone, "email": rec.guardian_email,
                    "street": rec.guardian_street, "city": rec.guardian_city, "company_id": rec.company_id.id})
            student = self.env["school.student"].create({
                "name": rec.name, "gender": rec.gender, "date_of_birth": rec.date_of_birth, "image_1920": rec.image_1920,
                "section_id": rec.section_id.id, "company_id": rec.company_id.id, "previous_school": rec.previous_school,
                "medical_alert": rec.medical_alert,
                "guardian_link_ids": [Command.create({"guardian_id": guardian.id, "relation": rec.guardian_relation,
                                                      "is_primary": True})]})
            rec.document_ids.write({"student_id": student.id})
            rec.with_context(school_enrol=True).write({"state": "enrolled", "student_id": student.id, "guardian_id": guardian.id})
        if len(self) == 1:
            return self.action_open_student()
        return True

    def action_open_student(self):
        self.ensure_one()
        return self._school_open(_("Student"), "school.student", res_id=self.student_id.id)
