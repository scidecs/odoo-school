# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import AccessError

from .compat import LIST_MODE

G = "scidecs_school."
# Fields with these groups are never readable by portal users, even over RPC.
STAFF = "scidecs_school.group_school_teacher,scidecs_school.group_school_fees"
TEACHER = "scidecs_school.group_school_teacher"
OFFICE = "scidecs_school.group_school_office"
GENDERS = [("female", "Female"), ("male", "Male"), ("other", "Other")]
RELATIONS = [("mother", "Mother"), ("father", "Father"), ("guardian", "Legal guardian"),
             ("grandparent", "Grandparent"), ("other", "Other")]


class SchoolMixin(models.AbstractModel):
    _name = "school.mixin"
    _description = "School: company and access helpers"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", string="School", required=True, index=True,
                                 default=lambda self: self.env.company)

    def _school_allowed(self, group):
        return self.env.su or self.env.user.has_group(G + group)

    def _school_require(self, group):
        if not self._school_allowed(group):
            raise AccessError(_("You need the \"%s\" role to do this.",
                                self.env.ref(G + group).sudo().name))

    def _school_open(self, name, model, domain=None, context=None, res_id=False, view_mode="list,form", target="current"):
        action = {"type": "ir.actions.act_window", "name": name, "res_model": model, "target": target,
                  "view_mode": "form" if res_id else view_mode.replace("list", LIST_MODE), "context": context or {}}
        action["views"] = [(False, mode) for mode in action["view_mode"].split(",")]
        if res_id:
            action["res_id"] = res_id
        else:
            action["domain"] = domain or []
        return action
