# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .compat import sql_constraints


class SchoolHostel(models.Model):
    _name = "school.hostel"
    _inherit = ["school.mixin"]
    _description = "Hostel"
    _order = "name"

    name = fields.Char(required=True)
    kind = fields.Selection([("mixed", "Everyone"), ("female", "Girls"), ("male", "Boys")], required=True, default="mixed", string="For")
    warden_id = fields.Many2one("hr.employee", string="Warden", check_company=True)
    room_ids = fields.One2many("school.hostel.room", "hostel_id", string="Rooms")
    active = fields.Boolean(default=True)

    sql_constraints(locals(), ("uniq", "unique(name, company_id)", "This hostel already exists."))


class SchoolHostelRoom(models.Model):
    _name = "school.hostel.room"
    _description = "Hostel Room"
    _order = "hostel_id, name"

    name = fields.Char(string="Room", required=True)
    hostel_id = fields.Many2one("school.hostel", string="Hostel", required=True, ondelete="cascade", index=True)
    beds = fields.Integer(required=True, default=2)
    fee = fields.Monetary(string="Fee", help="Suggested amount when you charge the bed.")
    currency_id = fields.Many2one(related="hostel_id.company_id.currency_id")
    company_id = fields.Many2one(related="hostel_id.company_id", store=True, index=True)
    bed_ids = fields.One2many("school.bed", "room_id", string="Residents")
    beds_free = fields.Integer(string="Free beds", compute="_compute_free", store=True)

    sql_constraints(locals(),
                    ("uniq", "unique(name, hostel_id)", "This room already exists in the hostel."),
                    ("beds", "check(beds > 0)", "A room needs at least one bed."))

    @api.depends("beds", "bed_ids.state")
    def _compute_free(self):
        for room in self:
            room.beds_free = room.beds - len(room.bed_ids.filtered(lambda b: b.state == "active"))

    @api.constrains("beds")
    def _check_beds(self):
        if any(room.beds_free < 0 for room in self):
            raise ValidationError(_("More students live in the room than that."))

    @api.depends("name", "hostel_id.name")
    def _compute_display_name(self):
        for room in self:
            room.display_name = "%s, %s" % (room.hostel_id.name or "", room.name or "")


class SchoolBed(models.Model):
    _name = "school.bed"
    _inherit = ["school.mixin"]
    _description = "Hostel Place"
    _order = "id desc"

    student_id = fields.Many2one("school.student", string="Student", required=True, check_company=True, ondelete="restrict", index=True)
    room_id = fields.Many2one("school.hostel.room", string="Room", required=True, check_company=True, ondelete="restrict", index=True,
                              domain="[('beds_free', '>', 0)]")
    hostel_id = fields.Many2one(related="room_id.hostel_id", store=True)
    date_start = fields.Date(string="Moved in", required=True, default=fields.Date.context_today)
    date_end = fields.Date(string="Moved out", readonly=True, copy=False)
    state = fields.Selection([("active", "Resident"), ("ended", "Moved out")], string="Status", default="active", required=True, copy=False)

    @api.depends("student_id", "room_id")
    def _compute_display_name(self):
        for bed in self:
            bed.display_name = "%s, %s" % (bed.student_id.name or "", bed.room_id.display_name or "")

    @api.constrains("student_id", "room_id", "state")
    def _check_place(self):
        for bed in self.filtered(lambda b: b.state == "active"):
            if self.search_count([("student_id", "=", bed.student_id.id), ("state", "=", "active"), ("id", "!=", bed.id)]):
                raise ValidationError(_("%s already has a hostel place.", bed.student_id.name))
            if self.search_count([("room_id", "=", bed.room_id.id), ("state", "=", "active")]) > bed.room_id.beds:
                raise ValidationError(_("%s is full.", bed.room_id.display_name))
            kind = bed.hostel_id.kind
            if kind != "mixed" and bed.student_id.gender != kind:
                raise ValidationError(_("%(hostel)s does not take %(student)s: check the hostel and the student's gender.",
                                        hostel=bed.hostel_id.name, student=bed.student_id.name))

    def _end(self, day):
        for bed in self:
            bed.write({"state": "ended", "date_end": max(day, bed.date_start)})

    def action_end(self):
        self._end(fields.Date.context_today(self))

    def action_charge(self):
        self.ensure_one()
        head = self.env["school.fee.head"].search([("kind", "=", "hostel"), ("company_id", "=", self.company_id.id)], limit=1)
        return self._school_open(_("Charge hostel"), "school.fee.charge", view_mode="form", target="new", context={
            "default_student_ids": self.student_id.ids, "default_amount": self.room_id.fee, "default_head_id": head.id,
            "default_label": _("Hostel: %s", self.room_id.display_name)})
