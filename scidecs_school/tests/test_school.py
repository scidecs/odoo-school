# -*- coding: utf-8 -*-
from datetime import timedelta

from psycopg2 import IntegrityError

from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, tagged
from odoo.tools import mute_logger

from .common import SchoolCommon

PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


@tagged("post_install", "-at_install")
class TestSchoolFlow(SchoolCommon):

    def test_admission_to_certificate(self):
        """The whole life of one student, run by a manager who has no HR rights."""
        env = self.env(user=self.manager_user, su=False)
        admission = env["school.admission"].create({
            "name": "Dee", "grade_id": self.section.grade_id.id, "year_id": self.year.id, "guardian_name": "Dora", "guardian_email": "dora@example.com",
            "medical_alert": "Asthma", "image_1920": PIXEL})
        self.assertTrue(admission.reference)
        admission.action_apply()
        self.assertEqual(len(admission.document_ids), 3)
        with self.assertRaises(UserError):
            admission.action_offer()
        admission.section_id = self.section
        admission.action_offer()
        admission.action_enrol()
        student = admission.student_id
        self.assertEqual((student.section_id, student.medical_alert), (self.section, "Asthma"))
        self.assertEqual(student.guardian_link_ids.guardian_id.name, "Dora")
        self.assertEqual(len(student.document_ids), 3)
        self.assertEqual(student.enrolment_ids.result, "current")
        self.assertTrue(student.image_128, "The photo moves with the child")
        with self.assertRaises(UserError):
            admission.action_enrol()

        register = env["school.attendance"].create({"section_id": self.section.id, "date": self.today - timedelta(days=1)})
        self.assertIn(student, register.line_ids.student_id)
        register.action_submit()
        self.assertEqual(student.attendance_rate, 100)

        fees = self._bill(self._plan()).filtered(lambda f: f.student_id == student).with_env(env)
        self.assertEqual((fees.amount_billed, fees.amount_due, fees.is_overdue), (1000, 1000, True))
        action = fees.action_receive_payment()
        env[action["res_model"]].with_context(**action["context"]).create({"group_payment": True})._create_payments()
        self.assertEqual((fees.amount_due, fees.amount_paid), (0, 1000))
        payment = env["account.payment"].search([("partner_id", "=", fees.payer_id.id)])
        self.assertEqual(payment._school_receipt_moves().school_student_id, student)

        copy = env["school.book"].create({"name": "Atlas", "copy_ids": [Command.create({"name": "A-1"})]}).copy_ids
        loan = env["school.book.loan"].create({"copy_id": copy.id, "student_id": student.id})
        certificate = env["school.certificate"].create({"student_id": student.id})
        self.assertEqual((certificate.fees_due, certificate.books_due), (0, 1))
        with self.assertRaises(UserError):
            certificate.action_approve()
        loan.action_return()
        certificate.invalidate_recordset()
        certificate.action_approve()
        certificate.action_issue()
        self.assertEqual((student.state, student.enrolment_ids.result), ("left", "left"))
        with self.assertRaises(UserError):
            certificate.conduct = "excellent"
        certificate.action_cancel()
        self.assertEqual(student.state, "active")

    def test_guardian_is_never_matched_silently(self):
        admission = self.env["school.admission"].create({
            "name": "Eve", "grade_id": self.section.grade_id.id, "year_id": self.year.id, "section_id": self.section.id, "company_id": self.company.id,
            "guardian_name": "Someone", "guardian_email": "MUM@example.com"})
        with self.assertRaises(UserError):
            admission.action_enrol()
        self.assertFalse(admission.student_id)
        admission.guardian_id = self.mum
        admission.action_enrol()
        self.assertEqual(admission.student_id.guardian_link_ids.guardian_id, self.mum)

    def test_seats_and_numbers(self):
        self.section.capacity = 2
        with self.assertRaises(ValidationError):
            self._student("Fay", self.section, self.mum)
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.cr.savepoint():
            self.env["school.student"].create({"name": "Gus", "admission_no": self.ann.admission_no, "company_id": self.company.id})
        self.section.action_number_students()
        self.assertEqual((self.ann.roll_no, self.ben.roll_no), ("1", "2"))
        with self.assertRaises(ValidationError):
            self.ann.date_of_birth = self.today + timedelta(days=1)
        with self.assertRaises(ValidationError):
            self.ann.guardian_link_ids.filtered(lambda l: l.guardian_id == self.dad).is_primary = True

    def test_attendance(self):
        register = self._register(Ann="absent", Ben="leave")
        self.assertEqual((register.total, register.absent, register.rate), (2, 1, 0))
        self._register(days=2, Ann="half")
        self.assertEqual(self.ann.attendance_rate, 25)
        with self.assertRaises(UserError):
            register.line_ids[0].status = "present"
        with self.assertRaises(UserError):
            register.unlink()
        with self.assertRaises(ValidationError):
            self.env["school.attendance"].create({"section_id": self.section.id, "date": self.today + timedelta(days=1)})
        self.env["school.event"].create({"name": "Founders day", "kind": "holiday", "company_id": self.company.id,
                                         "date_start": self.today - timedelta(days=3), "date_end": self.today - timedelta(days=3)})
        with self.assertRaises(ValidationError):
            self._register(days=3)

    def test_absence_message_goes_to_own_guardians_only(self):
        before = self.env["mail.message"].search([], order="id desc", limit=1).id
        register = self._register(Ann="absent")
        self.ann.guardian_link_ids.filtered(lambda l: l.guardian_id == self.dad).portal_access = False
        register.action_notify_absent()
        messages = self.env["mail.message"].search([("id", ">", before), ("subject", "ilike", "Ann was absent")])
        self.assertEqual(messages.notified_partner_ids, self.mum.partner_id)
        self.assertFalse(register.message_partner_ids & (self.mum | self.aunt).partner_id, "Guardians never follow a class register")
        count = self.env["mail.message"].search_count([])
        register.action_notify_absent()
        self.assertEqual(self.env["mail.message"].search_count([]), count, "Told once only")

    def test_exam(self):
        exam = self._exam()
        self.assertEqual(len(exam.mark_ids), 4)
        ann = exam.mark_ids.filtered(lambda m: m.student_id == self.ann)
        ben = exam.mark_ids - ann
        with self.assertRaises(ValidationError):
            ann[0].marks = 101
        with self.assertRaises(ValidationError):
            ann[0].marks = -1
        ann.write({"marks": 80})
        with self.assertRaises(UserError):
            exam.action_publish()
        ben[0].status = "absent"
        ben[1].status = "exempt"
        exam.show_rank = True
        exam.action_publish()
        cards = {c.student_id: c for c in exam.card_ids}
        self.assertEqual((cards[self.ann].percentage, cards[self.ann].grade, cards[self.ann].result, cards[self.ann].rank), (80, "A", "pass", 1))
        self.assertEqual((cards[self.ben].maximum, cards[self.ben].result, cards[self.ben].rank), (100, "fail", 2))
        with self.assertRaises(UserError):
            ann[0].marks = 90
        with self.assertRaises(UserError):
            cards[self.ann].teacher_remark = "Late change"
        exam.action_unpublish()
        ann[0].marks = 90
        exam.action_publish()
        self.assertEqual(cards[self.ann].percentage, 85)
        # A late admission gets marks without losing the others.
        exam.action_unpublish()
        self._student("Hal", self.section, self.mum)
        exam.action_open_marks_entry()
        self.assertEqual((len(exam.mark_ids), exam.pending_count, ann[0].marks), (6, 2, 90))

    def test_grade_scale(self):
        scale = self.env["school.grade.scale"].search([("company_id", "=", self.company.id)])
        self.assertEqual([scale._grade_for(p) for p in (0, 34.99, 35, 79.99, 79.996, 100)], ["F", "F", "E", "B", "A", "A+"])
        with self.assertRaises(ValidationError):
            scale.line_ids.filtered(lambda l: l.min_percent == 0).unlink()
            scale._check_lines()

    def test_timetable_clash(self):
        first, second = self.env["school.period"].search([("company_id", "=", self.company.id), ("is_break", "=", False)], limit=2)
        room = self.env["school.room"].create({"name": "R1", "company_id": self.company.id})
        Slot = self.env["school.slot"]
        base = {"section_id": self.section.id, "day": "0", "period_id": first.id, "subject_id": self.maths.id, "teacher_id": self.teacher.id, "room_id": room.id}
        slot = Slot.create(base)
        for change in ({"subject_id": self.art.id, "teacher_id": self.other.id, "room_id": False},      # section
                       {"section_id": self.section2.id, "room_id": False},                                # teacher
                       {"section_id": self.section2.id, "teacher_id": self.other.id}):                    # room
            with self.assertRaises(ValidationError):
                Slot.create(dict(base, **change))
        Slot.create(dict(base, section_id=self.section2.id, period_id=second.id))
        with self.assertRaises(ValidationError):
            second.time_start = first.time_start
        grid = self.section._timetable_grid()
        self.assertEqual((len(grid["days"]), len(grid["rows"]), grid["rows"][0]["slots"][0]), (5, 5, slot))

    def test_fee_rounding_and_concession(self):
        plan = self._plan(amount=100, shares=((33.33, 0, 1), (33.33, 0, 2), (33.34, 40, 45)))
        self.env["school.concession"].create({"student_id": self.ann.id, "name": "Sibling", "kind": "percent", "value": 10, "year_id": self.year.id,
                                              "company_id": self.company.id}).action_approve()
        self.env["school.concession"].create({"student_id": self.ben.id, "name": "Scholarship", "kind": "percent", "value": 100, "year_id": self.year.id,
                                              "company_id": self.company.id}).action_approve()
        fees = self._bill(plan)
        ann = fees.filtered(lambda f: f.student_id == self.ann)
        self.assertAlmostEqual(sum(ann.invoice_ids.mapped("amount_total")), 90)
        self.assertEqual(ann.invoice_ids.mapped("state").count("draft"), 1, "The later instalment waits")
        self.assertAlmostEqual(ann.amount_billed + ann.amount_coming, 90)
        self.assertEqual(set(ann.invoice_ids.filtered(lambda m: m.state == "draft").mapped("auto_post")), {"at_date"})
        self.assertFalse(fees.filtered(lambda f: f.student_id == self.ben).invoice_ids, "Fully covered")
        with self.assertRaises(UserError):
            ann.action_create_invoices()
        with self.assertRaises(ValidationError):
            self._plan(shares=((50, 0, 1), (40, 0, 2)))

    def test_fixed_concession_never_below_zero(self):
        concession = self.env["school.concession"].create({
            "student_id": self.ann.id, "name": "Grant", "kind": "fixed", "value": 5000, "year_id": self.year.id, "company_id": self.company.id})
        concession.action_approve()
        fee = self._bill(self._plan()).filtered(lambda f: f.student_id == self.ann)
        self.assertFalse(fee.invoice_ids)
        with self.assertRaises(UserError):
            concession.value = 10

    def test_late_fee_once(self):
        plan = self._plan(late_fee=50, late_head_id=self.heads["late"].id, late_grace_days=5)
        fee = self._bill(plan).filtered(lambda f: f.student_id == self.ann)
        fee.action_charge_late_fee()
        fee.action_charge_late_fee()
        late = fee.invoice_ids.filtered(lambda m: m.school_kind == "late")
        self.assertEqual((len(late), late.amount_total, fee.amount_billed), (1, 50, 1050))

    def test_single_charge_and_fine(self):
        self.company.school_fine_per_day = 2
        book = self.env["school.book"].create({"name": "Maps", "company_id": self.company.id, "copy_ids": [Command.create({"name": "M-1"})]})
        loan = self.env["school.book.loan"].create({"copy_id": book.copy_ids.id, "student_id": self.ann.id, "company_id": self.company.id,
                                                     "date_issue": self.today - timedelta(days=20), "date_due": self.today - timedelta(days=5)})
        self.assertEqual((loan.days_late, loan.fine, book.copies_free), (5, 10, 0))
        with self.assertRaises(ValidationError):
            self.env["school.book.loan"].create({"copy_id": book.copy_ids.id, "student_id": self.ben.id, "company_id": self.company.id})
        loan.action_return()
        self.assertEqual(book.copies_free, 1)
        action = loan.action_charge_fine()
        self.env["school.fee.charge"].with_context(**action["context"]).create({"company_id": self.company.id}).action_charge()
        self.assertEqual((loan.fine_state, self.ann.fees_due), ("charged", 10))
        with self.assertRaises(UserError):
            loan.action_charge_fine()

    def test_transport_and_hostel(self):
        vehicle = self.env["school.vehicle"].create({"name": "V1", "seats": 1, "company_id": self.company.id})
        route = self.env["school.route"].create({"name": "R", "vehicle_id": vehicle.id, "company_id": self.company.id,
                                                 "stop_ids": [Command.create({"name": "Gate", "fee": 30})]})
        Pass = self.env["school.bus.pass"]
        first = Pass.create({"student_id": self.ann.id, "route_id": route.id, "stop_id": route.stop_ids.id, "company_id": self.company.id})
        with self.assertRaises(ValidationError):
            Pass.create({"student_id": self.ben.id, "route_id": route.id, "stop_id": route.stop_ids.id, "company_id": self.company.id})
        hostel = self.env["school.hostel"].create({"name": "H", "kind": "female", "company_id": self.company.id,
                                                   "room_ids": [Command.create({"name": "1", "beds": 1})]})
        with self.assertRaises(ValidationError):
            self.env["school.bed"].create({"student_id": self.ann.id, "room_id": hostel.room_ids.id, "company_id": self.company.id})
        self.ann.gender = "female"
        bed = self.env["school.bed"].create({"student_id": self.ann.id, "room_id": hostel.room_ids.id, "company_id": self.company.id})
        self.assertEqual(hostel.room_ids.beds_free, 0)
        certificate = self.env["school.certificate"].create({"student_id": self.ann.id, "company_id": self.company.id})
        certificate.action_approve()
        certificate.action_issue()
        self.assertEqual((first.state, bed.state, route.riders, hostel.room_ids.beds_free), ("ended", "ended", 0, 1))

    def test_promotion(self):
        next_year = self.env["school.year"].create({"name": "Next", "date_start": self.year.date_end + timedelta(days=1),
                                                    "date_end": self.year.date_end + timedelta(days=365), "company_id": self.company.id})
        up, again = self.env["school.section"].create([
            {"grade_id": s.grade_id.id, "year_id": next_year.id, "name": "A", "company_id": self.company.id} for s in (self.section2, self.section)])
        form = Form(self.env["school.promotion"].with_company(self.company))
        form.section_id = self.section
        self.assertEqual((form.year_id, form.target_section_id, form.repeat_section_id), (next_year, up, again))
        wizard = form.save()
        wizard.line_ids.filtered(lambda l: l.student_id == self.ben).result = "repeat"
        wizard.action_promote()
        self.assertEqual((self.ann.section_id, self.ben.section_id), (up, again))
        self.assertEqual(sorted(self.ann.enrolment_ids.mapped("result")), ["current", "promoted"])

    def test_setup_twice_and_overview(self):
        count = self.env["school.section"].search_count([])
        self.env["school.setup"].create({"year_name": "Test year", "date_start": self.year.date_start, "date_end": self.year.date_end,
                                         "classes": "One\nTwo", "sections": "A", "company_id": self.company.id}).action_create()
        self.assertEqual(self.env["school.section"].search_count([]), count)
        self._register(Ann="absent", days=0)
        self._bill(self._plan())
        overview = self.env["school.overview"].with_user(self.manager_user).browse(
            self.env["school.overview"].with_user(self.manager_user)._open()["res_id"])
        self.assertEqual((overview.students, overview.absent_today, overview.fees_due), (3, 1, 2000))
        for figure in ("students", "admissions", "registers_missing", "absent_today", "marks_missing", "books_late", "fees_due", "fees_overdue"):
            self.assertTrue(overview.with_context(figure=figure).action_open()["res_model"])

    def test_empty_company(self):
        """A database with nothing in it: the first screens open and explain themselves."""
        company = self.env["res.company"].create({"name": "Blank School"})
        user = self._user("t_blank", "scidecs_school.group_school_manager")
        user.write({"company_ids": [Command.set(company.ids)], "company_id": company.id})
        env = self.env(user=user, su=False, context={"allowed_company_ids": company.ids})
        self.assertIn(env["school.overview"]._open()["res_model"], ("school.overview", "school.setup"))
        for model in ("school.student", "school.exam", "school.fee", "school.slot"):
            self.assertFalse(env[model].search([]))
        with self.assertRaises(UserError):
            env["school.setup"].create({"classes": "  ", "sections": "A"}).action_create()
        env["school.setup"].create({}).action_create()
        self.assertEqual(env["school.section"].search_count([]), 10)
        self.assertEqual(env["school.overview"].browse(env["school.overview"]._open()["res_id"]).students, 0)

    def test_reports(self):
        exam = self._exam(publish=True)
        fees = self._bill(self._plan())
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=fees[0].invoice_ids.ids).create({"group_payment": True})._create_payments()
        payment = self.env["account.payment"].search([("partner_id", "=", fees[0].payer_id.id)], limit=1)
        certificate = self.env["school.certificate"].create({"student_id": self.cat.id, "company_id": self.company.id})
        Report = self.env["ir.actions.report"]
        for name, record, expected in (
                ("report_card", exam.card_ids.filtered(lambda c: c.student_id == self.ann), "Ann"), ("report_transfer_certificate", certificate, "Cat"),
                ("report_fee_statement", fees[0], fees[0].student_name), ("report_fee_receipt", payment, fees[0].student_name),
                ("report_timetable", self.section, "Timetable"), ("report_id_card", self.ann, self.ann.admission_no)):
            html = Report._render_qweb_html("scidecs_school.%s" % name, record.ids)[0].decode()
            self.assertIn(expected, html, name)

    def test_sample_data(self):
        """The sample school loads completely in a company without one."""
        company = self.env["res.company"].create({"name": "Sample School"})
        self.assertTrue(self.env["school.demo"].with_company(company)._load())
        self.assertEqual(self.env["school.student"].search_count([("company_id", "=", company.id)]), 24)
        self.assertFalse(self.env["school.demo"].with_company(company)._load(), "Never loaded twice")
