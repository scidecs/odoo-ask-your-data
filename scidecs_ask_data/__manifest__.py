# -*- coding: utf-8 -*-
{
    "name": "Ask Your Data (AI)",
    "summary": "Ask a question in plain English, get an Odoo report",
    "description": """
Ask Your Data (AI)
==================
Type a question such as "sales by salesperson last quarter". An AI model, used with your own key, turns it into a
report definition. Odoo checks the definition and runs it with the rights of the person asking.

* The AI receives your question and the names of models and fields. It never receives your records.
* The AI never writes SQL or code, and the app never changes a record you ask about.
* Table, chart, the filters in words and the records behind the figures.
* Saved reports run again without AI.
* Google Gemini, OpenAI, Anthropic Claude or a local model.

Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.
""",
    "version": "18.0.1.0.1",
    "category": "Productivity",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-ask-your-data",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail"],
    "data": [
        "security/ask_groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "data/ask_data.xml",
        "views/ask_question_views.xml",
        "views/ask_settings_views.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
