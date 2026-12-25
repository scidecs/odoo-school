# School Management ERP

A free school app for **Odoo 17, 18, 19 and 20**, Community and Enterprise: admissions, students and guardians, attendance,
timetable, exams and report cards, fees through Odoo invoices, transfer certificates, library, transport, hostel and a
parent portal. One module, `scidecs_school`. Published by [Scidecs](https://www.scidecs.com) under LGPL-3.

## Start

1. Install **School Management ERP**. It needs Odoo's Invoicing, Employees and Portal apps, which Odoo installs with it.
2. Set up a chart of accounts in Invoicing if the company has none. Fees need one; everything else works without.
3. **School > Configuration > Set-up Assistant** creates the school year, classes, sections, subjects, periods, a grading
   scale and the fee types. Running it again only adds what is missing.
4. Give people a role in their user settings (see below). A teacher also needs an employee record linked to their user.
5. Enrol students from an admission, type them in, or import them from a spreadsheet with Odoo's import.

## What it does

| Area | What happens |
|---|---|
| Admissions | Enquiry, application, seat offer and enrolment. *Enrol* creates the student and the guardian and hands over the documents. A guardian who already uses the same email is pointed out, never linked silently. |
| Students | Guardians, class history per year, documents, photo, medical alert, ID card. *Move to the Next Year* promotes, repeats or completes a whole section. |
| Attendance | One register per section and day. Everyone starts as present. Holidays and future days are refused. Guardians of absent children can be emailed, one message per child. |
| Timetable | A section, a teacher or a room cannot be in two lessons at once. Printed per section and shown to parents when you allow it. |
| Exams | Papers, marks, a grading scale you can edit, optional rank, report cards as PDF. Publishing locks the marks and shows the cards to parents. |
| Fees | A plan with fee types and instalments creates ordinary Odoo invoices. Concessions need a manager's approval. Late fees are charged once per instalment. Receipts and statements as PDF. |
| Leaving | A transfer certificate checks unpaid fees and library books, and ends the bus pass and the hostel place. |
| Library, transport, hostel | Copies, loans and fines; routes, stops, seats and passes; rooms and beds. Each area can be switched off in *Settings > School*. |
| Parent portal | Own children only: attendance, published report cards, calendar, timetable, bus, library books, and the invoices billed to that parent. |

## Roles

| Role | Can do |
|---|---|
| School: Teacher | Sees the students of their own sections, takes attendance there and enters marks for the subjects they teach |
| School: Office | Admissions, students, timetable, exams, library, transport and hostel for the whole school. No fees |
| School: Fees | Fee plans, concessions, invoices and payments. Includes Odoo's Invoicing rights. No medical data, notes or marks |
| School: Manager | Everything, and approves concessions, results and transfer certificates |

Each Odoo company is a separate school: record rules keep their students, fees and settings apart.

## Children's data

- A guardian reaches a child only through the link on the student's record. Untick *On portal* and the access ends
  at once, for the pages and for the records behind them.
- Medical alerts and blood groups are for the child's teachers and the office. Office notes and documents are for the office only.
- The app has no fields for national identity numbers such as Aadhaar. Do not type them into other fields.

## Known limits

- One report card per exam: no combined card for the whole year and no grades for conduct or activities.
- Attendance is per day, not per lesson.
- The late fee is a fixed amount per instalment, charged when someone presses the button. No daily penalty.
- A concession approved after billing does not change invoices that already exist. Use a credit note.
- Only the person billed sees the fees on the portal, not the other guardian.
- A parent with children in two companies needs both companies on their portal user.
- Not included: online admission form, payment gateway set-up, SMS or WhatsApp messages, bus tracking, homework, substitute
  teachers, payroll, and government reporting formats such as UDISE+, APAAR or DigiLocker.

## Not tested for real

The app has automatic tests and was used with made-up data on a local Odoo. It has not yet run in a live school, with a real
mail server, with a payment provider or with thousands of students.

## Development

`main` holds the Odoo 19 form. `python3 scripts/make_series.py <17|18|19|20> <folder>` writes the tree for a series. Access rights
are generated: edit `scripts/make_security.py` and run it. Tests: `odoo-bin -i scidecs_school --test-enable --test-tags /scidecs_school`.

## Usage reporting and update alerts

After an install or upgrade from Apps, an administrator is asked once for an email or phone number for update alerts and set-up help. *Skip* sends no contact details and you are not asked again. The daily usage report is separate: see it, or turn it off, in Updates & Alerts.

The app checks once a day for updates and critical fixes and shows them in *School > Updates & Alerts*. The daily report
contains an install ID, the Odoo address, company names and country, Odoo and app versions, user counts,
record counts for this app and an alert contact if you entered one. Never students, parents, staff, marks, fees or any school record.
Turn it off on the same screen. Each administrator gets one to-do per new version, removed after the upgrade.
