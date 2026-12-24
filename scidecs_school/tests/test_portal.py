# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from .common import SchoolCommon


@tagged("post_install", "-at_install")
class TestSchoolPortal(SchoolCommon, HttpCase):
    """Children's data: a guardian reaches their own children and nothing else.
    Mum: Ann and Cat. Dad: Ann. Aunt: Ben."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.mum_user = cls._portal("t_mum", cls.mum)
        cls.dad_user = cls._portal("t_dad", cls.dad)
        cls.aunt_user = cls._portal("t_aunt", cls.aunt)

    def _get(self, url, user):
        self.authenticate(user.login, user.login)
        return self.url_open(url, allow_redirects=False)

    def test_own_children_only(self):
        Student = self.env["school.student"]
        self.assertEqual(Student.with_user(self.mum_user).search([]), self.ann | self.cat)
        self.assertEqual(Student.with_user(self.dad_user).search([]), self.ann)
        self.assertEqual(Student.with_user(self.aunt_user).search([]), self.ben)
        for user, other in ((self.dad_user, self.cat), (self.dad_user, self.ben), (self.aunt_user, self.ann)):
            with self.assertRaises(AccessError):
                other.with_user(user).read(["name"])

    @mute_logger("odoo.http")
    def test_pages(self):
        self.assertEqual(self._get("/my/school/%s" % self.ann.id, self.dad_user).status_code, 200)
        self.assertIn("Ann", self._get("/my", self.dad_user).text)
        page = self._get("/my/school", self.mum_user)
        self.assertIn("Ann", page.text)
        self.assertIn("Cat", page.text)
        self.assertNotIn("Ben", page.text)
        # Guessing the address of another child, one that does not exist, and one after access was withdrawn.
        for student_id in (self.cat.id, self.ben.id, 99999999):
            self.assertEqual(self._get("/my/school/%s" % student_id, self.dad_user).status_code, 404)
        self.ann.guardian_link_ids.filtered(lambda l: l.guardian_id == self.dad).portal_access = False
        self.assertEqual(self._get("/my/school/%s" % self.ann.id, self.dad_user).status_code, 404)
        self.assertFalse(self.env["school.student"].with_user(self.dad_user).search([]))
        self.assertEqual(self._get("/my/school/%s" % self.ann.id, self.mum_user).status_code, 200)
        self.logout()
        self.assertIn("/web/login", self.url_open("/my/school/%s" % self.ann.id, allow_redirects=False).headers.get("Location", ""))

    @mute_logger("odoo.http")
    def test_full_page(self):
        self._register(Ann="absent")
        exam = self._exam(publish=True)
        self._bill(self._plan())
        period = self.env["school.period"].search([("company_id", "=", self.company.id)], limit=1)
        self.env["school.slot"].create({"section_id": self.section.id, "day": "0", "period_id": period.id, "subject_id": self.maths.id, "teacher_id": self.teacher.id})
        self.section.action_toggle_timetable()
        self.env["school.event"].create([
            {"name": "Picnic", "kind": "event", "company_id": self.company.id, "date_start": self.today, "date_end": self.today, "audience": audience}
            for audience in ("all",)])
        route = self.env["school.route"].create({"name": "Loop", "company_id": self.company.id, "stop_ids": [Command.create({"name": "Gate"})]})
        self.env["school.bus.pass"].create({"student_id": self.ann.id, "route_id": route.id, "stop_id": route.stop_ids.id, "company_id": self.company.id})
        book = self.env["school.book"].create({"name": "Atlas", "company_id": self.company.id, "copy_ids": [Command.create({"name": "A-1"})]})
        self.env["school.book.loan"].create({"copy_id": book.copy_ids.id, "student_id": self.ann.id, "company_id": self.company.id})
        page = self._get("/my/school/%s" % self.ann.id, self.mum_user)
        self.assertEqual(page.status_code, 200)
        for text in ("Finals", "Atlas", "Loop", "Picnic", "Tess Teacher", "Maths", "/my/invoices/"):
            self.assertIn(text, page.text)
        for secret in ("Secret office note", "Ben"):
            self.assertNotIn(secret, page.text)
        self.assertNotIn("/my/invoices/", self._get("/my/school/%s" % self.ann.id, self.dad_user).text, "Only the payer sees the fees")
        card = exam.card_ids.filtered(lambda c: c.student_id == self.ann)
        self.assertEqual(self._get("/my/school/report-card/%s" % card.id, self.aunt_user).status_code, 404)

    def test_report_card_file(self):
        exam = self._exam(publish=True)
        card = exam.card_ids.filtered(lambda c: c.student_id == self.ann)
        answer = self._get("/my/school/report-card/%s" % card.id, self.dad_user)
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.headers["Cache-Control"], "no-store")
        exam.action_unpublish()
        with mute_logger("odoo.http"):
            self.assertEqual(self._get("/my/school/report-card/%s" % card.id, self.dad_user).status_code, 404)

    def test_results_hidden_until_published(self):
        exam = self._exam()
        exam.mark_ids.write({"marks": 60})
        exam.action_make_cards()
        for model in ("school.mark", "school.report.card"):
            self.assertFalse(self.env[model].with_user(self.mum_user).search([]), model)
        exam.action_publish()
        cards = self.env["school.report.card"].with_user(self.mum_user).search([])
        self.assertEqual(cards.sudo().student_id, self.ann)
        with self.assertRaises(AccessError):
            cards.read(["rank"])
        marks = self.env["school.mark"].with_user(self.dad_user).search([])
        self.assertEqual(marks.sudo().student_id, self.ann)
        exam.action_unpublish()
        self.assertFalse(self.env["school.report.card"].with_user(self.mum_user).search([]))

    def test_records_behind_the_pages(self):
        """What the same login could ask for directly, without the pages."""
        self._register(Ann="absent", Ben="absent")
        self._register(days=2)
        lines = self.env["school.attendance.line"].with_user(self.dad_user).search([])
        self.assertEqual(lines.sudo().student_id, self.ann)
        draft = self.env["school.attendance"].create({"section_id": self.section.id, "date": self.today - timedelta(days=4), "company_id": self.company.id})
        self.assertNotIn(draft.line_ids.filtered(lambda l: l.student_id == self.ann), self.env["school.attendance.line"].with_user(self.dad_user).search([]))
        ann = self.ann.with_user(self.dad_user)
        for field in ("medical_alert", "note", "blood_group", "previous_school", "guardian_link_ids", "portal_partner_ids", "document_ids",
                      "enrolment_ids", "fees_due"):
            with self.assertRaises(AccessError, msg=field):
                ann.read([field])
        with self.assertRaises(AccessError):
            self.env["school.student"].with_user(self.dad_user).search([("medical_alert", "ilike", "n")])
        for model in ("school.guardian", "school.student.guardian", "school.admission", "school.document", "school.concession",
                      "school.enrolment", "school.certificate", "school.attendance", "school.exam", "school.section"):
            with self.assertRaises(AccessError, msg=model):
                self.env[model].with_user(self.dad_user).search([])
        for values in ({"name": "X"}, {"portal_partner_ids": [Command.link(self.dad.partner_id.id)]}):
            with self.assertRaises(AccessError):
                ann.write(values)
        with self.assertRaises(AccessError):
            ann.unlink()

    def test_events_for_parents(self):
        values = {"kind": "event", "company_id": self.company.id, "date_start": self.today, "date_end": self.today}
        kinds = dict(self.env["school.event"]._fields["audience"].selection)
        staff = next(key for key in kinds if key != "all")
        self.env["school.event"].create([dict(values, name="Fair", audience="all"), dict(values, name="Staff talk", audience=staff)])
        self.assertEqual(self.env["school.event"].with_user(self.dad_user).search([]).mapped("name"), ["Fair"])

    def test_payer_opens_own_invoice(self):
        fee = self._bill(self._plan()).filtered(lambda f: f.student_id == self.ann)
        move = fee.invoice_ids[:1]
        self.assertEqual(self._get("/my/invoices/%s" % move.id, self.mum_user).status_code, 200)
        self.assertNotEqual(self._get("/my/invoices/%s" % move.id, self.dad_user).status_code, 200)
        self.assertEqual(self.env["school.fee"].with_user(self.mum_user).search([]), fee)
        self.assertFalse(self.env["school.fee"].with_user(self.dad_user).search([]))
