# -*- coding: utf-8 -*-
{
    "name": "School Management ERP",
    "summary": "Admissions, fees, attendance, exams and parent portal",
    "description": """
School Management ERP
=====================
Admissions, fees, attendance, exams and parent portal. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.
""",
    "version": "19.0.1.0.2",
    "category": "Services",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-school",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "mail", "product", "account", "hr", "portal"],
    "data": [
        "security/school_groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "data/school_data.xml",
        "report/school_reports.xml",
        "views/school_certificate_views.xml",
        "views/school_student_views.xml",
        "views/school_structure_views.xml",
        "views/school_classroom_views.xml",
        "views/school_exam_views.xml",
        "views/school_fee_views.xml",
        "views/school_campus_views.xml",
        "views/school_overview_views.xml",
        "views/portal_templates.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "demo": ["demo/school_demo.xml"],
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
