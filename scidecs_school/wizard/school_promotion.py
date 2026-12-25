# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class SchoolPromotion(models.TransientModel):
    _name = "school.promotion"
    _inherit = ["school.mixin"]
    _description = "Move Students to the Next Year"

    section_id = fields.Many2one("school.section", string="From section", required=True, check_company=True)
    year_id = fields.Many2one("school.year", string="To school year", required=True, check_company=True)
    target_section_id = fields.Many2one("school.section", string="Promoted students go to", check_company=True,
                                        domain="[('year_id', '=', year_id)]")
    repeat_section_id = fields.Many2one("school.section", string="Repeating students go to", check_company=True,
                                        domain="[('year_id', '=', year_id)]")
    line_ids = fields.One2many("school.promotion.line", "wizard_id", string="Students")

    @api.onchange("section_id")
    def _onchange_section(self):
        self.line_ids = [Command.clear()] + [Command.create({"student_id": s.id}) for s in self.section_id._active_students()]
        if self.section_id:
            self.year_id = self.env["school.year"].search(
                [("company_id", "=", self.section_id.company_id.id), ("date_start", ">", self.section_id.year_id.date_start)],
                order="date_start", limit=1)

    @api.onchange("year_id")
    def _onchange_year(self):
        Section = self.env["school.section"]
        source = self.section_id
        if source and self.year_id:
            later = self.env["school.grade"].search([("company_id", "=", source.company_id.id),
                                                     ("sequence", ">", source.grade_id.sequence)], limit=1)
            find = lambda grade: Section.search([("grade_id", "=", grade.id), ("year_id", "=", self.year_id.id), ("name", "=", source.name)], limit=1)
            self.target_section_id = find(later) if later else False
            self.repeat_section_id = find(source.grade_id)

    def action_promote(self):
        self.ensure_one()
        self._school_require("group_school_office")
        if self.year_id.date_start <= self.section_id.year_id.date_start:
            raise UserError(_("Choose a school year after %s.", self.section_id.year_id.name))
        targets = {"promoted": self.target_section_id, "repeat": self.repeat_section_id}
        lines = self.line_ids or self.env["school.promotion.line"].create(
            [{"wizard_id": self.id, "student_id": s.id} for s in self.section_id._active_students()])
        if not lines:
            raise UserError(_("There are no students to move."))
        for line in lines:
            student = line.student_id
            if student.section_id != self.section_id or student.state != "active":
                raise UserError(_("%s is no longer in this section.", student.name))
            history = student.enrolment_ids.filtered(lambda e: e.year_id == self.section_id.year_id)
            if line.result == "graduated":
                student.state = "graduated"
            else:
                target = targets[line.result]
                if not target:
                    raise UserError(_("Choose the section for %s.", student.name))
                if target.year_id != self.year_id:
                    raise UserError(_("%s is not a section of the new school year.", target.display_name))
                student.write({"section_id": target.id, "roll_no": False})
            history.result = line.result
        return self._school_open(_("Moved students"), "school.student", [("id", "in", lines.student_id.ids)])


class SchoolPromotionLine(models.TransientModel):
    _name = "school.promotion.line"
    _description = "Student to Move"

    wizard_id = fields.Many2one("school.promotion", required=True, ondelete="cascade")
    student_id = fields.Many2one("school.student", string="Student", required=True, ondelete="cascade")
    result = fields.Selection([("promoted", "Promoted"), ("repeat", "Repeats the class"), ("graduated", "Completed school")],
                              required=True, default="promoted")
