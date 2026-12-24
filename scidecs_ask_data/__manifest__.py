# -*- coding: utf-8 -*-
{
    "name": "Ask Your Data (AI)",
    "summary": "Ask a question in plain English, get an Odoo report",
    "description": """
Ask Your Data (AI)
==================
Ask a question in plain English, get an Odoo report. Free, for Odoo 18, 19 and 20, Community and Enterprise.
""",
    "version": "19.0.1.0.0",
    "category": "Productivity",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-ask-your-data",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
