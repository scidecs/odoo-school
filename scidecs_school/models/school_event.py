# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .compat import sql_constraints


class SchoolEvent(models.Model):
    _name = "school.event"
    _inherit = ["school.mixin"]
    _description = "School Calendar"
    _order = "date_start, id"

    name = fields.Char(required=True)
    kind = fields.Selection([("holiday", "Holiday"), ("event", "Event"), ("exam", "Exams"), ("meeting", "Parents' meeting"),
                             ("notice", "Notice")], required=True, default="event",
                            help="Attendance cannot be taken on a holiday.")
    date_start = fields.Date(string="From", required=True, default=fields.Date.context_today)
    date_end = fields.Date(string="To", required=True, default=fields.Date.context_today)
    audience = fields.Selection([("all", "Parents and staff"), ("staff", "Staff only")], required=True, default="all")
    grade_ids = fields.Many2many("school.grade", string="Classes", check_company=True, help="Leave empty for the whole school.")
    description = fields.Text(string="Details")

    sql_constraints(locals(), ("dates", "check(date_end >= date_start)", "The last day cannot be before the first."))

    @api.onchange("date_start")
    def _onchange_date_start(self):
        if self.date_start and (not self.date_end or self.date_end < self.date_start):
            self.date_end = self.date_start

    @api.model
    def _holiday_on(self, day, section):
        return self.search([("kind", "=", "holiday"), ("company_id", "=", section.company_id.id), ("date_start", "<=", day),
                            ("date_end", ">=", day), "|", ("grade_ids", "=", False), ("grade_ids", "in", section.grade_id.ids)],
                           limit=1)
