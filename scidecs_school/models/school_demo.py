# -*- coding: utf-8 -*-
"""Made-up sample school, loaded only with Odoo's demo data. Every name, address and number is invented."""
import random
from datetime import timedelta

from odoo import api, fields, models
from odoo.fields import Command

CHILDREN = ["Asha Venn", "Bodhi Venn", "Cara Solano", "Dev Marlowe", "Elin Prasada", "Farid Okello", "Gita Hallow", "Hugo Fenwick",
            "Isha Corwin", "Jonah Corwin", "Kavi Thornby", "Lena Quist", "Milan Ferro", "Nila Ashcombe", "Omar Pell", "Pia Rostam",
            "Rohan Wexley", "Sana Wexley", "Tara Lindqvist", "Uma Castell", "Viren Holt", "Wren Adebo", "Yara Kestrel", "Zubin Marsh"]
BOYS = ("Bodhi", "Dev", "Farid", "Hugo", "Jonah", "Kavi", "Milan", "Omar", "Rohan", "Viren", "Zubin")
TEACHERS = ["Meera Fielding", "Oscar Dunmore", "Rhea Callow", "Samir Tolland", "Ines Barrowe", "Leo Hartnell"]


class SchoolDemo(models.AbstractModel):
    _name = "school.demo"
    _description = "School sample data"

    @api.model
    def _load(self):
        env = self.env
        company = env.company
        if env["school.year"].search_count([("company_id", "=", company.id)]):
            return False
        rng = random.Random(7)
        today = fields.Date.context_today(self)
        env["school.setup"].create({"classes": "Class 1\nClass 2\nClass 3\nClass 4\nClass 5"}).action_create()
        year = env["school.year"]._current(company)
        middle = year.date_start + (year.date_end - year.date_start) / 2
        env["school.term"].create([
            {"name": "Term 1", "year_id": year.id, "date_start": year.date_start, "date_end": middle},
            {"name": "Term 2", "year_id": year.id, "date_start": middle + timedelta(days=1), "date_end": year.date_end}])
        teachers = env["hr.employee"].create([{"name": n, "company_id": company.id} for n in TEACHERS])
        rooms = env["school.room"].create([{"name": "Room %s" % n, "capacity": 40, "company_id": company.id} for n in range(101, 106)])
        sections = env["school.section"].search([("year_id", "=", year.id)], order="grade_sequence")
        subjects = env["school.subject"].search([("company_id", "=", company.id)])
        for index, section in enumerate(sections):
            section.write({"class_teacher_id": teachers[index].id, "room_id": rooms[index].id})
            for number, allocation in enumerate(section.allocation_ids):
                allocation.teacher_id = teachers[(index + number) % len(teachers)]

        # Families: every eighth guardian has two children.
        students = env["school.student"]
        guardian = None
        for index, name in enumerate(CHILDREN):
            first, last = name.split()
            if index % 8 != 1:
                parent = "%s %s" % (rng.choice(["Anna", "Kiran", "Maya", "Daniel", "Noor", "Peter"]), last)
                guardian = env["school.guardian"].create({"name": parent, "phone": "+00 555 01%02d" % index, "company_id": company.id,
                                                          "email": "%s.%s@example.com" % (parent.split()[0].lower(), last.lower())})
            section = sections[index % 5 if index >= 12 else index % 2 + 3]
            students |= env["school.student"].create({
                "name": name, "section_id": section.id, "gender": "male" if first in BOYS else "female", "company_id": company.id,
                "date_of_birth": today - timedelta(days=365 * (6 + section.grade_sequence // 10) + rng.randrange(300)),
                "guardian_link_ids": [Command.create({"guardian_id": guardian.id, "relation": "guardian", "is_primary": True})]})
        students[2].medical_alert = "Allergic to peanuts. Medicine is kept at the school office."
        sections.action_number_students()

        for name, grade, state in (("Theo Brandl", 0, "enquiry"), ("Mina Osei", 1, "enquiry"), ("Arlo Finch", 0, "applied"),
                                   ("Suri Dale", 2, "applied"), ("Nico Varga", 1, "offered")):
            admission = env["school.admission"].create({
                "name": name, "grade_id": sections[grade].grade_id.id, "year_id": year.id, "company_id": company.id,
                "guardian_name": "Parent of %s" % name, "guardian_phone": "+00 555 0199", "source": rng.choice(["visit", "phone", "referral"])})
            if state != "enquiry":
                admission.action_apply()
            if state == "offered":
                admission.section_id = sections[grade]
                admission.action_offer()

        env["school.event"].create([
            {"name": "Annual sports day", "kind": "event", "date_start": today + timedelta(days=12), "date_end": today + timedelta(days=12), "company_id": company.id},
            {"name": "Parents' meeting", "kind": "meeting", "date_start": today + timedelta(days=20), "date_end": today + timedelta(days=20), "company_id": company.id}])
        days = [today - timedelta(days=n) for n in range(14, 0, -1)]
        for day in [d for d in days if d.weekday() < 5 and d >= year.date_start]:
            for section in sections:
                register = env["school.attendance"].create({"section_id": section.id, "date": day, "company_id": company.id})
                for line in register.line_ids:
                    line.status = rng.choices(["present", "absent", "late", "leave"], [90, 6, 3, 1])[0]
                register.action_submit()

        periods = env["school.period"].search([("company_id", "=", company.id), ("is_break", "=", False)])
        for index, section in enumerate(sections):
            count = len(section.allocation_ids)
            for day in range(5):
                for number, period in enumerate(periods):
                    allocation = section.allocation_ids[(number + day) % count]
                    busy = env["school.slot"].search_count([("day", "=", str(day)), ("period_id", "=", period.id), ("teacher_id", "=", allocation.teacher_id.id)])
                    env["school.slot"].create({"section_id": section.id, "day": str(day), "period_id": period.id, "subject_id": allocation.subject_id.id,
                                               "teacher_id": False if busy else allocation.teacher_id.id, "room_id": section.room_id.id})
            section.timetable_published = True

        for name, section, publish in (("Unit test 1", sections[3], True), ("Mid-term exam", sections[4], False)):
            exam = env["school.exam"].create({"name": name, "grade_id": section.grade_id.id, "year_id": year.id, "section_ids": [Command.set(section.ids)],
                                              "date_start": today - timedelta(days=10), "date_end": today - timedelta(days=6), "company_id": company.id})
            exam.action_add_papers()
            exam.action_open_marks_entry()
            for mark in exam.mark_ids if publish else exam.mark_ids[:len(exam.mark_ids) // 2]:
                mark.marks = rng.randint(38, 98)
            if publish:
                exam.action_make_cards()
                exam.card_ids.write({"teacher_remark": "Works steadily and takes part in class."})
                exam.action_publish()

        for title, author, number in (("The Paper Lighthouse", "R. Ellory", 3), ("Rivers of the World", "J. Kasten", 2), ("Numbers at Play", "S. Imbri", 2)):
            env["school.book"].create({"name": title, "author": author, "company_id": company.id,
                                       "copy_ids": [Command.create({"name": "%s-%s" % (title[:3].upper(), n)}) for n in range(1, number + 1)]})
        copies = env["school.book.copy"].search([("company_id", "=", company.id)], limit=3)
        for copy, student, ago in zip(copies, students, (20, 5, 2)):
            env["school.book.loan"].create({"copy_id": copy.id, "student_id": student.id, "date_issue": today - timedelta(days=ago),
                                            "date_due": today - timedelta(days=ago - 14), "company_id": company.id})
        vehicle = env["school.vehicle"].create({"name": "BUS 01", "seats": 30, "driver_phone": "+00 555 0150", "company_id": company.id})
        route = env["school.route"].create({"name": "North loop", "vehicle_id": vehicle.id, "company_id": company.id, "stop_ids": [
            Command.create({"name": "Clock Tower", "time_pickup": 7.5, "time_drop": 15.5, "fee": 900}),
            Command.create({"name": "Mill Bridge", "time_pickup": 7.75, "time_drop": 15.25, "fee": 700})]})
        for student in students[:6]:
            env["school.bus.pass"].create({"student_id": student.id, "route_id": route.id, "stop_id": route.stop_ids[student.id % 2].id, "company_id": company.id})
        hostel = env["school.hostel"].create({"name": "Lakeside House", "company_id": company.id, "room_ids": [
            Command.create({"name": "L%s" % n, "beds": 2, "fee": 4000}) for n in range(1, 4)]})
        for student in students[20:23]:
            env["school.bed"].create({"student_id": student.id, "room_id": hostel.room_ids.filtered("beds_free")[0].id, "company_id": company.id})
        self._load_fees(year, sections, students, today)
        return True

    def _load_fees(self, year, sections, students, today):
        env = self.env
        company = env.company
        if not env["account.journal"].search_count([("type", "=", "sale"), ("company_id", "=", company.id)]):
            return  # no chart of accounts yet
        heads = {kind: env["school.fee.head"].search([("kind", "=", kind), ("company_id", "=", company.id)], limit=1) for kind in ("tuition", "exam", "late")}
        plan = env["school.fee.plan"].create({
            "name": "Classes 1 to 5, %s" % year.name, "year_id": year.id, "company_id": company.id, "grade_ids": [Command.set(sections.grade_id.ids)],
            "late_fee": 250, "late_head_id": heads["late"].id,
            "line_ids": [Command.create({"head_id": heads["tuition"].id, "amount": 36000}), Command.create({"head_id": heads["exam"].id, "amount": 1500})],
            "instalment_ids": [
                Command.create({"name": "Instalment 1", "percent": 40, "date_invoice": today - timedelta(days=60), "date_due": today - timedelta(days=45)}),
                Command.create({"name": "Instalment 2", "percent": 30, "date_invoice": today - timedelta(days=10), "date_due": today + timedelta(days=5)}),
                Command.create({"name": "Instalment 3", "percent": 30, "date_invoice": today + timedelta(days=60), "date_due": today + timedelta(days=75)})]})
        env["school.concession"].create({"student_id": students[1].id, "name": "Sibling concession", "kind": "percent", "value": 10,
                                         "head_ids": [Command.set(heads["tuition"].ids)], "year_id": year.id, "company_id": company.id}).action_approve()
        env["school.fee.generate"].create({"plan_id": plan.id, "company_id": company.id}).action_generate()
        fees = env["school.fee"].search([("plan_id", "=", plan.id)])
        for fee in fees[:18]:
            move = fee.invoice_ids.filtered(lambda m: m.state == "posted").sorted("invoice_date_due")[:1]
            env["account.payment.register"].with_context(active_model="account.move", active_ids=move.ids).create({})._create_payments()
