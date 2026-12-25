# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    school_loan_days = fields.Integer(string="Library loan days", default=14)
    school_loan_limit = fields.Integer(string="Books per student", default=3)
    school_fine_per_day = fields.Monetary(string="Library fine per day", default=0)


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    group_school_library = fields.Boolean("Library", implied_group="scidecs_school.group_school_library")
    group_school_transport = fields.Boolean("Transport", implied_group="scidecs_school.group_school_transport")
    group_school_hostel = fields.Boolean("Hostel", implied_group="scidecs_school.group_school_hostel")
    school_currency_id = fields.Many2one(related="company_id.currency_id", string="School currency")
    school_loan_days = fields.Integer(related="company_id.school_loan_days", readonly=False)
    school_loan_limit = fields.Integer(related="company_id.school_loan_limit", readonly=False)
    school_fine_per_day = fields.Monetary(related="company_id.school_fine_per_day", readonly=False, currency_field="school_currency_id")


class ResGroups(models.Model):
    _inherit = "res.groups"

    @api.model
    def _school_group_heading(self):
        """Show the four roles under one School heading: a category on Odoo 18, a privilege from 19."""
        ref = self.env.ref
        roles = self.browse([ref("scidecs_school.group_school_" + r).id for r in ("teacher", "fees", "office", "manager")])
        if "privilege_id" in self._fields:
            field, model = "privilege_id", "res.groups.privilege"
        else:
            field, model = "category_id", "ir.module.category"
        if roles[0][field]:
            return
        # First install: the administrator runs the school until roles are given out.
        self.env.ref("base.user_admin").write({"group_ids" if "group_ids" in self.env["res.users"]._fields else "groups_id": [(4, roles[3].id)]})
        heading = self.env[model].create({"name": "School"})
        self.env["ir.model.data"].create({"module": "scidecs_school", "name": "school_role_heading", "model": model,
                                          "res_id": heading.id, "noupdate": True})
        roles.write({field: heading.id})
