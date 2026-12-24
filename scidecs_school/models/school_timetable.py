# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .compat import sql_constraints

DAYS = [("0", "Monday"), ("1", "Tuesday"), ("2", "Wednesday"), ("3", "Thursday"), ("4", "Friday"), ("5", "Saturday"), ("6", "Sunday")]


def hhmm(value):
    minutes = round((value or 0.0) * 60)
    return "%02d:%02d" % divmod(minutes, 60)


class SchoolPeriod(models.Model):
    _name = "school.period"
    _inherit = ["school.mixin"]
    _description = "Period"
    _order = "time_start, id"

    name = fields.Char(required=True)
    time_start = fields.Float(string="Starts", required=True)
    time_end = fields.Float(string="Ends", required=True)
    is_break = fields.Boolean(string="Break", help="Shown on the timetable; no lessons can be placed in it.")

    sql_constraints(locals(), ("times", "check(time_start >= 0 and time_end <= 24 and time_end > time_start)",
                               "A period must end after it starts, within one day."))

    @api.depends("name", "time_start", "time_end")
    def _compute_display_name(self):
        for period in self:
            period.display_name = "%s (%s-%s)" % (period.name, hhmm(period.time_start), hhmm(period.time_end))

    @api.constrains("time_start", "time_end", "is_break")
    def _check_lessons(self):
        self.env["school.slot"].sudo().search([("period_id", "in", self.ids)])._check_clash()


class SchoolSlot(models.Model):
    _name = "school.slot"
    _description = "Lesson"
    _order = "day, time_start, id"
    _check_company_auto = True

    section_id = fields.Many2one("school.section", string="Section", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="section_id.company_id", store=True, index=True)
    year_id = fields.Many2one(related="section_id.year_id", store=True, index=True)
    day = fields.Selection(DAYS, required=True, default="0", index=True, group_expand=True)
    period_id = fields.Many2one("school.period", string="Period", required=True, ondelete="restrict", check_company=True,
                                domain="[('is_break', '=', False)]")
    time_start = fields.Float(related="period_id.time_start", string="Starts", store=True)
    time_end = fields.Float(related="period_id.time_end", string="Ends", store=True)
    subject_id = fields.Many2one("school.subject", string="Subject", required=True, ondelete="restrict", check_company=True)
    teacher_id = fields.Many2one("hr.employee", string="Teacher", index=True, check_company=True)
    room_id = fields.Many2one("school.room", string="Room", index=True, check_company=True)
    # Readable by parents, who cannot open employees, subjects or rooms.
    subject_name = fields.Char(related="subject_id.name", string="Subject name")
    teacher_name = fields.Char(related="teacher_id.name", string="Teacher name")
    room_name = fields.Char(related="room_id.name", string="Room name")

    @api.depends("section_id", "subject_id", "day")
    def _compute_display_name(self):
        days = dict(self._fields["day"]._description_selection(self.env))
        for slot in self:
            slot.display_name = "%s, %s" % (slot.subject_id.name or "", days.get(slot.day, ""))

    @api.onchange("subject_id", "section_id")
    def _onchange_subject(self):
        if self.section_id and self.subject_id:
            allocation = self.section_id.allocation_ids.filtered(lambda a: a.subject_id == self.subject_id)
            self.teacher_id = allocation.teacher_id or self.teacher_id
            self.room_id = self.room_id or self.section_id.room_id

    @api.constrains("section_id", "day", "period_id", "teacher_id", "room_id")
    def _check_clash(self):
        """The section, the teacher and the room can each be in one lesson at a time, across the whole school."""
        days = dict(self._fields["day"]._description_selection(self.env))
        for slot in self:
            if slot.period_id.is_break:
                raise ValidationError(_("%s is a break: choose another period.", slot.period_id.name))
            year = slot.section_id.year_id
            same_time = self.sudo().search([
                ("id", "!=", slot.id), ("day", "=", slot.day), ("company_id", "=", slot.section_id.company_id.id),
                ("section_id.year_id", "=", year.id), ("period_id.time_start", "<", slot.period_id.time_end),
                ("period_id.time_end", ">", slot.period_id.time_start)])
            for other in same_time:
                when = "%s %s-%s" % (days[slot.day], hhmm(other.period_id.time_start), hhmm(other.period_id.time_end))
                if other.section_id == slot.section_id:
                    raise ValidationError(_("%(section)s already has %(subject)s on %(when)s.", section=slot.section_id.display_name,
                                            subject=other.subject_id.name, when=when))
                if slot.teacher_id and other.teacher_id == slot.teacher_id:
                    raise ValidationError(_("%(teacher)s already teaches %(section)s on %(when)s.", teacher=slot.teacher_id.name,
                                            section=other.section_id.display_name, when=when))
                if slot.room_id and other.room_id == slot.room_id:
                    raise ValidationError(_("%(room)s is already used by %(section)s on %(when)s.", room=slot.room_id.name,
                                            section=other.section_id.display_name, when=when))

    @api.model
    def _grid(self, slots, periods):
        """Rows for the printed and portal timetable: [(period, [slot or None per day])], and the days used."""
        days = [day for day in DAYS if day[0] in set(slots.mapped("day")) or int(day[0]) < 5]
        labels = dict(self._fields["day"]._description_selection(self.env))
        by_key = {(slot.day, slot.period_id.id): slot for slot in slots}
        rows = [{"label": period["name"], "time": "%s - %s" % (hhmm(period["time_start"]), hhmm(period["time_end"])),
                 "is_break": period["is_break"], "slots": [by_key.get((day[0], period["id"])) for day in days]}
                for period in periods]
        return {"days": [labels[day[0]] for day in days], "rows": rows}


class SchoolSection(models.Model):
    _inherit = "school.section"

    def _timetable_grid(self):
        self.ensure_one()
        periods = self.env["school.period"].sudo().search([("company_id", "=", self.company_id.id)])
        slots = self.env["school.slot"].search([("section_id", "=", self.id)])
        return self.env["school.slot"]._grid(slots, periods.read(["name", "time_start", "time_end", "is_break"]))
