#!/usr/bin/env python3
"""Write the access files from one list, so Odoo 18/19 (ir.model.access + ir.rule) and Odoo 20 (ir.access) never drift apart."""
import csv, io, pathlib
from xml.sax.saxutils import escape

SEC = next(p.parent for p in pathlib.Path(__file__).resolve().parent.parent.glob("*/__manifest__.py")) / "security"
T, F, O, M, P = (
    "group_school_teacher", "group_school_fees", "group_school_office", "group_school_manager", "base.group_portal")
ME = "[user.partner_id.id]"
OWN_SECTION = "('section_id.teacher_user_ids', 'in', [user.id])"
CHILD = "('student_id.portal_partner_ids', 'in', %s)" % ME
# (model, group, operations, domain). An empty domain means every record of the user's companies.
ROWS = []
def add(models, grants):
    for model in models.split():
        for group, ops, domain in grants:
            ROWS.append((model, group, ops, domain))
# Set-up data: staff read, office maintains
add("school.year school.term school.room school.subject school.grade school.period", [(T, "r", ""), (F, "r", ""), (O, "crud", "")])
add("school.section", [(T, "r", "[('teacher_user_ids', 'in', [user.id])]"), (F, "r", ""), (O, "crud", "")])
add("school.allocation", [(T, "r", "[%s]" % OWN_SECTION), (O, "crud", "")])
add("school.grade.scale school.grade.scale.line", [(T, "r", ""), (O, "crud", "")])
# People
add("school.student", [(T, "r", "[%s]" % OWN_SECTION), (F, "r", ""), (O, "cru", ""), (M, "crud", ""),
                       (P, "r", "[('portal_partner_ids', 'in', %s)]" % ME)])
add("school.student.guardian", [(T, "r", "[('student_id.section_id.teacher_user_ids', 'in', [user.id])]"), (F, "r", ""), (O, "crud", "")])
add("school.guardian", [(T, "r", "[('link_ids.student_id.section_id.teacher_user_ids', 'in', [user.id])]"), (F, "r", ""), (O, "cru", ""), (M, "crud", "")])
add("school.enrolment", [(T, "r", "[('student_id.section_id.teacher_user_ids', 'in', [user.id])]"), (F, "r", ""), (O, "cru", ""), (M, "crud", "")])
add("school.document", [(O, "crud", "")])
add("school.admission", [(O, "crud", "")])
# Classroom
add("school.attendance", [(T, "cru", "[%s]" % OWN_SECTION), (O, "crud", "")])
add("school.attendance.line", [(T, "crud", "[('register_id.section_id.teacher_user_ids', 'in', [user.id])]"), (O, "crud", ""),
                               (P, "r", "[('state', '=', 'done'), %s]" % CHILD)])
add("school.event", [(T, "r", ""), (F, "r", ""), (O, "crud", ""),
                     (P, "r", "[('audience', '=', 'all'), '|', ('grade_ids', '=', False), ('grade_ids.section_ids.student_ids.portal_partner_ids', 'in', %s)]" % ME)])
add("school.slot", [(T, "r", ""), (O, "crud", ""),
                    (P, "r", "[('section_id.timetable_published', '=', True), ('section_id.student_ids.portal_partner_ids', 'in', %s)]" % ME)])
add("school.exam", [(T, "r", "[('section_ids.teacher_user_ids', 'in', [user.id])]"), (O, "crud", "")])
add("school.exam.paper", [(T, "r", "[('exam_id.section_ids.teacher_user_ids', 'in', [user.id])]"), (O, "crud", "")])
add("school.mark", [(T, "r", "['|', ('teacher_user_id', '=', user.id), ('section_id.class_teacher_id.user_id', '=', user.id)]"),
                    (T, "u", "[('teacher_user_id', '=', user.id)]"), (O, "crud", ""),
                    (P, "r", "[('exam_id.state', '=', 'published'), %s]" % CHILD)])
add("school.report.card", [(T, "ru", "[('section_id.class_teacher_id.user_id', '=', user.id)]"), (O, "crud", ""),
                           (P, "r", "[('exam_id.state', '=', 'published'), %s]" % CHILD)])
# Fees
add("school.fee.head school.fee.plan school.fee.plan.line school.fee.instalment school.concession", [(F, "crud", "")])
add("school.fee", [(F, "crud", ""), (P, "r", "[('payer_id', '=', user.partner_id.id), %s]" % CHILD)])
# Library, transport, hostel, certificates
add("school.book school.book.copy", [(T, "r", ""), (O, "crud", "")])
add("school.book.loan", [(O, "crud", ""), (P, "r", "[%s]" % CHILD)])
add("school.vehicle school.route school.route.stop school.hostel school.hostel.room school.bed", [(O, "crud", "")])
add("school.bus.pass", [(O, "crud", ""), (P, "r", "[%s]" % CHILD)])
add("school.certificate", [(O, "cru", ""), (M, "crud", "")])
# Forms that are not stored
add("school.fee.generate school.fee.charge", [(F, "crud", "")])
add("school.promotion school.promotion.line", [(O, "crud", "")])
add("school.setup", [(M, "crud", "")])
add("school.overview", [(T, "crud", ""), (F, "crud", "")])
TRANSIENT = {"school.fee.generate", "school.fee.charge", "school.promotion", "school.promotion.line", "school.setup", "school.overview"}

usage = ("access_school_usage_settings", "school.usage.settings", "school.usage.settings", "base.group_system")
def gid(group): return group if "." in group else "scidecs_school." + group
def rid(model, group, i): return "%s_%s%s" % (model.replace(".", "_"), group.split("_")[-1], "_%d" % i if i else "")
models = list(dict.fromkeys(r[0] for r in ROWS))
new, old, rules = [["id", "name", "model_id", "group_id/id", "operation", "domain"], [*usage, "crud", ""]], \
    [["id", "name", "model_id:id", "group_id:id", "perm_read", "perm_write", "perm_create", "perm_unlink"],
     [usage[0], usage[1], "model_school_usage_settings", usage[3], 1, 1, 1, 1]], []
def rule(xid, name, model, group, ops, domain):
    flags = "".join('\n        <field name="perm_%s" eval="%s"/>' % (n, k in ops) for n, k in (("read", "r"), ("write", "u"), ("create", "c"), ("unlink", "d")))
    grp = '\n        <field name="groups" eval="[(4, ref(\'%s\'))]"/>' % gid(group) if group else ""
    rules.append('    <record id="rule_%s" model="ir.rule">\n        <field name="name">%s</field>\n        <field name="model_id" ref="model_%s"/>'
                 '\n        <field name="domain_force">%s</field>%s%s\n    </record>' % (xid, name, model.replace(".", "_"), escape(domain), grp, flags))
for model in models:
    rows = [r for r in ROWS if r[0] == model]
    limited = any(r[3] for r in rows)
    grants, seen = {}, {}
    for _m, group, ops, domain in rows:
        i = seen[group] = seen.get(group, -1) + 1
        xid, name = rid(model, group, i), "School: %s, %s" % (model, group.split("_")[-1])
        new.append(["access_" + xid, name, model, gid(group), ops, domain])
        grants.setdefault(group, set()).update(ops)
        if limited:
            rule(xid, name, model, group, ops, domain or "[(1, '=', 1)]")
    for group, ops in grants.items():
        old.append(["access_" + rid(model, group, 0), "School: %s, %s" % (model, group.split("_")[-1]), "model_" + model.replace(".", "_"),
                    gid(group), *[int(k in ops) for k in "rucd"]])
    if model not in TRANSIENT:
        domain = "[('company_id', 'in', company_ids)]"
        new.append(["rule_%s_company" % model.replace(".", "_"), "School: %s, own companies" % model, model, "", "crud", domain])
        rule(model.replace(".", "_") + "_company", "School: %s, own companies" % model, model, None, "crud", domain)
for name, rows in (("ir.access.csv", new), ("ir.model.access.csv", old)):
    buf = io.StringIO(); csv.writer(buf, lineterminator="\n").writerows(rows); (SEC / name).write_text(buf.getvalue())
(SEC / "ir_rule_data.xml").write_text('<?xml version="1.0" encoding="utf-8"?>\n<!-- Written by scripts/make_security.py -->\n<odoo>\n' + "\n".join(rules) + "\n</odoo>\n")
print("%d models, %d grants" % (len(models), len(ROWS)))
