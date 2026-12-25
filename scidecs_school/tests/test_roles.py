# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import Form, tagged
from odoo.tools import mute_logger

from ..models.compat import ODOO_MAJOR
from .common import SchoolCommon


@tagged("post_install", "-at_install")
class TestSchoolRoles(SchoolCommon):

    def test_plain_user_sees_nothing(self):
        for model in ("school.student", "school.guardian", "school.admission", "school.attendance", "school.mark", "school.fee", "school.document",
                      "school.concession", "school.certificate", "school.report.card"):
            with self.assertRaises(AccessError, msg=model):
                self.env[model].with_user(self.plain_user).search([])

    def test_teacher_sees_own_sections(self):
        Student = self.env["school.student"].with_user(self.teacher_user)
        self.assertEqual(Student.search([]), self.ann | self.ben)
        with self.assertRaises(AccessError):
            self.cat.with_user(self.teacher_user).name
        ann = self.ann.with_user(self.teacher_user)
        self.assertEqual(ann.medical_alert, "Nuts")
        with self.assertRaises(AccessError):
            ann.note
        with self.assertRaises(AccessError):
            ann.read(["fees_due"])
        with self.assertRaises(AccessError):
            ann.name = "Changed"
        for model in ("school.fee", "school.concession", "school.admission", "school.document", "school.certificate"):
            with self.assertRaises(AccessError, msg=model):
                self.env[model].with_user(self.teacher_user).search([])

    def test_teacher_attendance(self):
        env = self.env(user=self.teacher_user, su=False)
        with Form(env["school.attendance"]) as form:
            form.section_id = self.section.with_env(env)
        register = form.record
        self.assertEqual(len(register.line_ids), 2)
        register.line_ids[0].status = "late"
        register.action_submit()
        with self.assertRaises(UserError):
            register.action_reopen()
        with self.assertRaises(AccessError):
            env["school.attendance"].create({"section_id": self.section2.id})
        register.with_user(self.office_user).action_reopen()
        self.assertEqual(register.state, "draft")

    def test_teacher_marks(self):
        exam = self._exam()
        Mark = self.env["school.mark"].with_user(self.teacher_user)
        own = Mark.search([("subject_id", "=", self.maths.id), ("exam_id", "=", exam.id)])
        self.assertEqual(len(own), 2)
        own[0].marks = 70
        self.assertEqual(own[0].status, "present")
        with self.assertRaises(UserError):
            own[0].student_id = self.cat
        art = exam.mark_ids.filtered(lambda m: m.subject_id == self.art)[0]
        with self.assertRaises(AccessError):
            art.with_user(self.teacher_user).marks = 10
        with self.assertRaises(UserError):
            exam.with_user(self.teacher_user).action_publish()
        with self.assertRaises(UserError):
            exam.with_user(self.office_user).action_publish()
        with self.assertRaises(UserError):
            exam.with_user(self.office_user).state = "published"

    def test_office_without_hr_rights(self):
        """The office plans teachers without being able to open employee files."""
        self.assertFalse(self.office_user.has_group("hr.group_hr_user"))
        env = self.env(user=self.office_user, su=False)
        section = self.section.with_env(env)
        self.assertEqual(section.class_teacher_id.name, "Tess Teacher")
        with Form(section) as form:
            form.class_teacher_id = self.other.with_env(env)
        period = env["school.period"].search([("is_break", "=", False)], limit=1)
        with Form(env["school.slot"]) as form:
            form.section_id = section
            form.period_id = period
            form.subject_id = self.maths.with_env(env)
            self.assertEqual(form.teacher_id.id, self.teacher.id)
        self.assertEqual(self.teacher_user in section.sudo().teacher_user_ids, True)
        self.assertTrue(env["school.overview"]._open())
        with self.assertRaises(AccessError):
            env["school.fee"].search([])
        with self.assertRaises(AccessError):
            self.ann.with_env(env).read(["fees_due"])

    def test_office_enrols(self):
        env = self.env(user=self.office_user, su=False)
        with Form(env["school.admission"]) as form:
            form.name = "Ivy"
            form.grade_id = self.section.grade_id.with_env(env)
            form.section_id = self.section.with_env(env)
            form.guardian_name = "Iris"
        form.record.action_apply()
        form.record.action_offer()
        form.record.action_enrol()
        self.assertEqual(form.record.student_id.section_id, self.section)
        certificate = env["school.certificate"].create({"student_id": form.record.student_id.id})
        with self.assertRaises(UserError):
            certificate.action_approve()
        with self.assertRaises(UserError):
            certificate.accept_dues = True

    def test_fees_user(self):
        env = self.env(user=self.fees_user, su=False)
        plan = self._plan().with_env(env)
        env["school.fee.generate"].create({"plan_id": plan.id}).action_generate()
        self.assertEqual(len(plan.fee_ids), 2)
        self.assertEqual(self.ann.with_env(env).fees_due, 1000)
        for field in ("medical_alert", "note", "blood_group"):
            with self.assertRaises(AccessError, msg=field):
                self.ann.with_env(env).read([field])
        with self.assertRaises(AccessError):
            env["school.mark"].search([])
        concession = env["school.concession"].create({"student_id": self.ann.id, "name": "X", "value": 5, "year_id": self.year.id})
        with self.assertRaises(UserError):
            concession.action_approve()
        with self.assertRaises(UserError):
            env["school.concession"].create({"student_id": self.ann.id, "name": "X", "value": 5, "year_id": self.year.id, "state": "approved"})
        concession.with_user(self.manager_user).action_approve()

    def test_multi_company(self):
        second = self.env["res.company"].create({"name": "Second School"})
        env2 = self.env(context=dict(self.env.context, allowed_company_ids=second.ids))
        env2["school.setup"].create({"classes": "One", "sections": "A"}).action_create()
        section = env2["school.section"].search([("company_id", "=", second.id)])
        guardian = env2["school.guardian"].create({"name": "Far", "company_id": second.id})
        zoe = self._student("Zoe", section, guardian)
        for user in (self.manager_user, self.office_user, self.fees_user):
            self.assertNotIn(zoe, self.env["school.student"].with_user(user).search([]))
            with self.assertRaises(AccessError):
                zoe.with_user(user).name
        for model in ("school.section", "school.year", "school.subject", "school.enrolment", "school.fee.head", "school.guardian", "school.grade.scale.line"):
            records = self.env[model].with_user(self.manager_user).search([])
            self.assertEqual(records.company_id, self.company, model)
        with self.assertRaises(UserError):
            self.ann.section_id = section
        with self.assertRaises(UserError):
            zoe.guardian_link_ids = [Command.create({"guardian_id": self.mum.id, "relation": "other"})]

    @mute_logger("odoo.addons.base.models.ir_model")
    def test_every_screen_opens(self):
        """Each menu, list and form loads for the roles that have it."""
        self._exam(publish=True)
        self._bill(self._plan())
        for user in (self.manager_user, self.office_user, self.teacher_user, self.fees_user):
            env = self.env(user=user, su=False)
            menus = env["ir.ui.menu"].search([("id", "child_of", self.env.ref("scidecs_school.menu_scidecs_school_root").id)])
            menus = menus.browse([m.id for m in menus if m.id in env["ir.ui.menu"]._visible_menu_ids()])
            opened = 0
            for menu in menus:
                action = menu.sudo().action
                if not action or action._name != "ir.actions.act_window" or not action.res_model.startswith(("school.", "account.move")):
                    continue
                model = env[action.res_model]
                views = [view for view in action.views if view[1] != "activity"]
                model.get_views(views)
                if not model._transient:
                    form_fields = model.get_views([(False, "form")])["models"][model._name]
                    if ODOO_MAJOR >= 18:
                        form_fields = form_fields["fields"]
                    for record in model.search([], limit=1):
                        record.web_read({name: {} for name, info in form_fields.items()
                                         if info["type"] not in ("one2many", "many2many", "binary")} if action.res_model != "account.move" else {"name": {}})
                opened += 1
            self.assertGreater(opened, 5, user.login)
