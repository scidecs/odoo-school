# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.fields import Command
from odoo.tests import new_test_user

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


class SchoolCommon(AccountTestInvoicingCommon):
    """One school with two sections, two teachers and two families. All names are made up."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(su=True, context=dict(cls.env.context, tracking_disable=True, no_reset_password=True))
        cls.company = cls.company_data["company"].with_env(cls.env)
        cls.today = fields.Date.context_today(cls.company)
        cls.env["school.setup"].create({
            "date_start": cls.today - timedelta(days=100), "date_end": cls.today + timedelta(days=200), "year_name": "Test year",
            "classes": "One\nTwo", "sections": "A", "seats": 10, "subjects": "Maths\nArt", "period_count": 4, "break_after": 2}).action_create()
        cls.year = cls.env["school.year"].search([("company_id", "=", cls.company.id)])
        cls.section, cls.section2 = cls.env["school.section"].search([("company_id", "=", cls.company.id)], order="grade_sequence")
        cls.maths, cls.art = cls.env["school.subject"].search([("company_id", "=", cls.company.id)], order="sequence")
        cls.heads = {h.kind: h for h in cls.env["school.fee.head"].search([("company_id", "=", cls.company.id)])}

        cls.teacher_user = cls._user("t_teacher", "scidecs_school.group_school_teacher")
        cls.other_user = cls._user("t_other", "scidecs_school.group_school_teacher")
        cls.office_user = cls._user("t_office", "scidecs_school.group_school_office")
        cls.fees_user = cls._user("t_fees", "scidecs_school.group_school_fees")
        cls.manager_user = cls._user("t_manager", "scidecs_school.group_school_manager")
        cls.plain_user = cls._user("t_plain", "base.group_user")
        cls.teacher, cls.other = cls.env["hr.employee"].create([
            {"name": "Tess Teacher", "user_id": cls.teacher_user.id, "company_id": cls.company.id},
            {"name": "Otto Other", "user_id": cls.other_user.id, "company_id": cls.company.id}])
        cls.section.class_teacher_id = cls.teacher
        cls.section2.class_teacher_id = cls.other
        cls._allocate(cls.section, cls.maths, cls.teacher)
        cls._allocate(cls.section, cls.art, cls.other)
        cls._allocate(cls.section2, cls.maths, cls.other)

        cls.mum, cls.dad, cls.aunt = cls.env["school.guardian"].create([
            {"name": name, "email": "%s@example.com" % name.lower(), "company_id": cls.company.id} for name in ("Mum", "Dad", "Aunt")])
        cls.ann = cls._student("Ann", cls.section, cls.mum, blood_group="O+", medical_alert="Nuts", note="Secret office note")
        cls.ben = cls._student("Ben", cls.section, cls.aunt)
        cls.cat = cls._student("Cat", cls.section2, cls.mum)
        cls.ann.guardian_link_ids = [Command.create({"guardian_id": cls.dad.id, "relation": "father"})]

    @classmethod
    def _user(cls, login, groups, **kw):
        return new_test_user(cls.env, login=login, groups=groups, company_id=cls.company.id,
                             company_ids=[Command.set(cls.company.ids)], **kw)

    @classmethod
    def _portal(cls, login, guardian):
        return new_test_user(cls.env, login=login, password=login, groups="base.group_portal", company_id=cls.company.id,
                             company_ids=[Command.set(cls.company.ids)], partner_id=guardian.partner_id.id)

    @classmethod
    def _allocate(cls, section, subject, teacher):
        line = section.allocation_ids.filtered(lambda a: a.subject_id == subject)
        if line:
            line.teacher_id = teacher
        else:
            section.allocation_ids = [Command.create({"subject_id": subject.id, "teacher_id": teacher.id})]

    @classmethod
    def _student(cls, name, section, guardian, **vals):
        return cls.env["school.student"].create(dict(vals, name=name, section_id=section.id, company_id=section.company_id.id, guardian_link_ids=[
            Command.create({"guardian_id": guardian.id, "relation": "mother", "is_primary": True})]))

    @classmethod
    def _plan(cls, amount=1000.0, shares=((40, -60, -40), (60, 0, 10)), **vals):
        """shares: (percent, invoice day, due day), days counted from today."""
        return cls.env["school.fee.plan"].create(dict({
            "name": "Plan", "year_id": cls.year.id, "company_id": cls.company.id, "grade_ids": [Command.set(cls.section.grade_id.ids)],
            "line_ids": [Command.create({"head_id": cls.heads["tuition"].id, "amount": amount})],
            "instalment_ids": [Command.create({
                "name": "Part %s" % number, "percent": percent, "date_invoice": cls.today + timedelta(days=start),
                "date_due": cls.today + timedelta(days=due)}) for number, (percent, start, due) in enumerate(shares, 1)]}, **vals))

    @classmethod
    def _bill(cls, plan):
        cls.env["school.fee.generate"].create({"plan_id": plan.id, "company_id": cls.company.id}).action_generate()
        return plan.fee_ids

    @classmethod
    def _exam(cls, section=None, publish=False):
        section = section or cls.section
        exam = cls.env["school.exam"].create({
            "name": "Finals", "grade_id": section.grade_id.id, "year_id": cls.year.id, "section_ids": [Command.set(section.ids)],
            "company_id": cls.company.id, "scale_id": cls.env["school.grade.scale"].search([("company_id", "=", cls.company.id)]).id})
        exam.action_add_papers()
        exam.action_open_marks_entry()
        if publish:
            for mark in exam.mark_ids:
                mark.marks = 80 if mark.subject_id == cls.maths else 50
            exam.action_publish()
        return exam

    @classmethod
    def _register(cls, section=None, days=1, **status):
        register = cls.env["school.attendance"].create({
            "section_id": (section or cls.section).id, "date": cls.today - timedelta(days=days), "company_id": cls.company.id})
        for name, value in status.items():
            register.line_ids.filtered(lambda l: l.student_id.name == name).status = value
        register.action_submit()
        return register
