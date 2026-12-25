# -*- coding: utf-8 -*-
"""Parent portal.

Every record is read as the signed-in user, so Odoo's record rules decide what a parent can see. Nothing here widens
access: an address with another child's number finds no record and answers "not found".
"""
from odoo import fields, http
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal


class SchoolPortal(CustomerPortal):

    def _school_children(self):
        """The signed-in guardian's own children. The filter repeats the record rule, so staff see only their own too."""
        Student = request.env["school.student"]
        if not Student.check_access_rights("read", raise_exception=False):
            return Student
        partner = request.env.user.partner_id
        if request.env.user._is_internal():
            links = request.env["school.student.guardian"].sudo().search(
                [("guardian_id.partner_id", "=", partner.id), ("portal_access", "=", True)])
            return Student.search([("id", "in", links.student_id.ids)])
        return Student.search([])

    def _school_child(self, student_id):
        return self._school_children().filtered(lambda s: s.id == student_id)

    def _prepare_portal_layout_values(self):
        values = super()._prepare_portal_layout_values()
        values["school_children"] = self._school_children()
        return values

    @http.route("/my/school", type="http", auth="user", website=True)
    def school_children(self, **_kw):
        children = self._school_children()
        if len(children) == 1:
            return request.redirect("/my/school/%s" % children.id)
        values = self._prepare_portal_layout_values()
        values.update(page_name="school", children=children)
        return request.render("scidecs_school.portal_children", values)

    @http.route("/my/school/<int:student_id>", type="http", auth="user", website=True)
    def school_child(self, student_id, **_kw):
        student = self._school_child(student_id)
        if not student:
            return request.not_found()
        env = request.env
        mine = [("student_id", "=", student.id)]
        today = fields.Date.context_today(student)
        cards = env["school.report.card"].search(mine + [("exam_state", "=", "published")])
        values = self._prepare_portal_layout_values()
        values.update({
            "page_name": "school_child", "student": student,
            "attendance": student.sudo()._attendance_summary(student.sudo().year_id.date_start, student.sudo().year_id.date_end),
            "absences": env["school.attendance.line"].search(mine + [("status", "!=", "present")], limit=20),
            "cards": cards,
            "invoices": env["account.move"].search([
                ("school_student_id", "=", student.id), ("state", "=", "posted"), ("move_type", "=", "out_invoice"),
                ("partner_id", "=", env.user.partner_id.id)], order="invoice_date_due desc"),
            "timetable": student.section_id.sudo()._timetable_grid()
            if student.state == "active" and student.section_id.sudo().timetable_published else None,
            "loans": env["school.book.loan"].search(mine + [("state", "=", "issued")]),
            "bus": env["school.bus.pass"].search(mine + [("state", "=", "active")], limit=1),
            "events": env["school.event"].search([
                ("date_end", ">=", today), ("company_id", "=", student.company_id.id), ("audience", "=", "all"),
                "|", ("grade_ids", "=", False), ("grade_ids", "in", student.sudo().grade_id.ids)], order="date_start", limit=15),
        })
        return request.render("scidecs_school.portal_child", values)

    @http.route("/my/school/report-card/<int:card_id>", type="http", auth="user", website=True)
    def school_report_card(self, card_id, **_kw):
        card = request.env["school.report.card"].search([
            ("id", "=", card_id), ("exam_state", "=", "published"), ("student_id", "in", self._school_children().ids)])
        if not card:
            return request.not_found()
        # The record was found with the parent's own rights; only the printing runs with more.
        pdf, _type = request.env["ir.actions.report"].sudo()._render_qweb_pdf("scidecs_school.report_card", card.ids)
        return request.make_response(pdf, headers=[
            ("Content-Type", "application/pdf"), ("Content-Length", len(pdf)), ("Cache-Control", "no-store"),
            ("Content-Disposition", "attachment; filename=report-card-%d.pdf" % card.id)])
