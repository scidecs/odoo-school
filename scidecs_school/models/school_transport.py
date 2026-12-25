# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .compat import sql_constraints


class SchoolVehicle(models.Model):
    _name = "school.vehicle"
    _inherit = ["school.mixin"]
    _description = "School Vehicle"
    _order = "name"

    name = fields.Char(string="Registration no.", required=True)
    seats = fields.Integer(required=True, default=40)
    driver_id = fields.Many2one("hr.employee", string="Driver", check_company=True)
    driver_phone = fields.Char(string="Driver's phone", help="Shown to the parents of children on this bus.")
    attendant_name = fields.Char(string="Attendant")
    active = fields.Boolean(default=True)

    sql_constraints(locals(),
                    ("uniq", "unique(name, company_id)", "This vehicle already exists."),
                    ("seats", "check(seats > 0)", "A vehicle needs at least one seat."))


class SchoolRoute(models.Model):
    _name = "school.route"
    _inherit = ["school.mixin"]
    _description = "Bus Route"
    _order = "name"

    name = fields.Char(required=True)
    vehicle_id = fields.Many2one("school.vehicle", string="Vehicle", check_company=True)
    stop_ids = fields.One2many("school.route.stop", "route_id", string="Stops", copy=True)
    pass_ids = fields.One2many("school.bus.pass", "route_id", string="Passes")
    riders = fields.Integer(compute="_compute_riders", store=True)
    seats = fields.Integer(related="vehicle_id.seats")
    active = fields.Boolean(default=True)

    sql_constraints(locals(), ("uniq", "unique(name, company_id)", "This route already exists."))

    @api.depends("pass_ids.state")
    def _compute_riders(self):
        for route in self:
            route.riders = len(route.pass_ids.filtered(lambda p: p.state == "active"))

    @api.constrains("vehicle_id")
    def _check_vehicle(self):
        for route in self:
            if route.vehicle_id and route.riders > route.vehicle_id.seats:
                raise ValidationError(_("%(vehicle)s has %(seats)s seats, but %(riders)s students use this route.",
                                        vehicle=route.vehicle_id.name, seats=route.vehicle_id.seats, riders=route.riders))


class SchoolRouteStop(models.Model):
    _name = "school.route.stop"
    _description = "Bus Stop"
    _order = "sequence, id"

    route_id = fields.Many2one("school.route", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Stop", required=True)
    time_pickup = fields.Float(string="Pick-up")
    time_drop = fields.Float(string="Drop")
    fee = fields.Monetary(string="Fee", help="Suggested amount when you charge the pass.")
    currency_id = fields.Many2one(related="route_id.company_id.currency_id")
    company_id = fields.Many2one(related="route_id.company_id", store=True, index=True)


class SchoolBusPass(models.Model):
    _name = "school.bus.pass"
    _inherit = ["school.mixin"]
    _description = "Bus Pass"
    _order = "id desc"

    student_id = fields.Many2one("school.student", string="Student", required=True, check_company=True, ondelete="restrict", index=True)
    section_id = fields.Many2one(related="student_id.section_id", string="Section")
    route_id = fields.Many2one("school.route", string="Route", required=True, check_company=True, ondelete="restrict", index=True)
    stop_id = fields.Many2one("school.route.stop", string="Stop", required=True, ondelete="restrict", domain="[('route_id', '=', route_id)]")
    direction = fields.Selection([("both", "Both ways"), ("pickup", "Morning only"), ("drop", "Afternoon only")], default="both", required=True)
    date_start = fields.Date(string="From", required=True, default=fields.Date.context_today)
    date_end = fields.Date(string="Until", readonly=True, copy=False)
    state = fields.Selection([("active", "Active"), ("ended", "Ended")], string="Status", default="active", required=True, copy=False)
    # Readable by parents, who cannot open routes, vehicles or employees.
    route_name = fields.Char(related="route_id.name", string="Route name")
    stop_name = fields.Char(related="stop_id.name", string="Stop name")
    time_pickup = fields.Float(related="stop_id.time_pickup")
    time_drop = fields.Float(related="stop_id.time_drop")
    vehicle_name = fields.Char(related="route_id.vehicle_id.name", string="Vehicle")
    driver_phone = fields.Char(related="route_id.vehicle_id.driver_phone")

    @api.depends("student_id", "route_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s, %s" % (rec.student_id.name or "", rec.route_name or "")

    @api.constrains("student_id", "route_id", "stop_id", "state")
    def _check_pass(self):
        for rec in self:
            if rec.stop_id.route_id != rec.route_id:
                raise ValidationError(_("The stop is not on this route."))
            if rec.state != "active":
                continue
            if self.search_count([("student_id", "=", rec.student_id.id), ("state", "=", "active"), ("id", "!=", rec.id)]):
                raise ValidationError(_("%s already has a bus pass.", rec.student_id.name))
            seats = rec.route_id.vehicle_id.seats
            if seats and self.search_count([("route_id", "=", rec.route_id.id), ("state", "=", "active")]) > seats:
                raise ValidationError(_("The bus on route %(route)s is full: %(seats)s seats.", route=rec.route_id.name, seats=seats))

    def _end(self, day):
        for rec in self:
            rec.write({"state": "ended", "date_end": max(day, rec.date_start)})

    def action_end(self):
        self._end(fields.Date.context_today(self))

    def action_charge(self):
        self.ensure_one()
        head = self.env["school.fee.head"].search([("kind", "=", "transport"), ("company_id", "=", self.company_id.id)], limit=1)
        return self._school_open(_("Charge transport"), "school.fee.charge", view_mode="form", target="new", context={
            "default_student_ids": self.student_id.ids, "default_amount": self.stop_id.fee, "default_head_id": head.id,
            "default_label": _("Transport: %s", self.route_id.name)})
