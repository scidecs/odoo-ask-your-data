# Ask Your Data (AI)

Ask a question in plain English, get an Odoo report. Free, LGPL-3, for Odoo 17, 18, 19 and 20, Community and Enterprise.
Published by [Scidecs](https://www.scidecs.com).

- `scidecs_ask_data/`: the Odoo module (depends only on `base`, `web` and `mail`; no extra Python packages)
- `scripts/make_series.py <17|18|19|20> <dest>`: writes the module in the form one Odoo version needs

## How it works

1. A user types a question, for example *sales by salesperson last quarter*.
2. Odoo sends the AI provider the question, today's date, the user's language and the names of the enabled models and
   fields. **Records are never sent.**
3. The AI answers with a report definition: model, filters, groups, figures, order, limit and chart, as plain JSON.
4. Odoo checks every part, builds the filter itself and runs the report with the rights of the person asking.
5. The screen shows how the question was understood, a table, a chart and a button to the underlying records.
6. A saved report runs again without AI. Periods such as *last quarter* are worked out again each time.

## What is sent to the AI provider

Sent: the question as typed, today's date, the user's language code, labels and technical names of the enabled models and
of the fields this user can read, the options of selection fields that are written in code (such as *Draft*, *Posted*),
and the administrator's hints for each model. If the first answer cannot be used, the reason is sent once more with a
request to correct it.

Not sent: records, record names, amounts, results, user names, company names or the database name. A name or amount that
someone types into the question is part of the question and is sent.

## Safety

- The AI never writes SQL, code or an Odoo domain. It only fills in names and values.
- Models: only those an administrator enabled. Technical and security models (`ir.*`, `res.users`, `mail.*` and others)
  can never be enabled.
- Fields: only fields the user can read. Fields that look like passwords, tokens or keys are always left out, and an
  administrator can hide more. A filter may follow one link, and only to a model that is enabled too.
- Reading only, without `sudo()`: access rights, record rules and company rules apply as everywhere in Odoo.
- At most 1,000 rows and 20 seconds per query.
- The definition is checked again every time a report is opened. Results are never stored, so a shared report shows each
  person only what that person may see.
- The key is kept in Odoo's system parameters, which only administrators can read. It is not shown again after saving.
  Like every system parameter it is part of database backups.

## Set-up

1. Install the module. The usual business models that are installed are enabled automatically.
2. *Ask Your Data > Configuration > Settings*: choose Google Gemini, OpenAI, Anthropic Claude or an OpenAI-compatible
   server (Ollama, LM Studio, OpenRouter), enter your key and choose **Save and Test Connection**.
3. Give people the group *Ask Your Data / User*. Administrators have it already.
4. After you install another app, such as Sales, choose **Add Usual Models** under *Configuration > Models*.

The ready-made reports work before a provider is connected.

Default AI models, from the providers' documentation in December 2026: `gemini-3.8-flash`, `gpt-6-luna` and
`claude-opus-5-6`. The name can be changed in the settings. Provider documentation:
[Gemini](https://ai.google.dev/gemini-api/docs), [OpenAI](https://developers.openai.com/api/docs/models),
[Claude](https://platform.claude.com/docs).

Limits: 100 AI requests in 24 hours for the database and 25 per user; both can be changed. A question counts as one
request, or two when the first answer had to be corrected. Questions sent at the same moment can pass a limit by one or two.

## Known limits

- **Live AI providers were not tested for this release.** The requests follow the providers' documentation and were tested
  with a simulated provider. Use **Save and Test Connection** first.
- An AI can misread a question. Check *How Odoo understood it* before you rely on a figure.
- One model per report, at most two groups and four figures. No formulas, percentages, comparisons of two periods in one
  report or follow-up questions.
- Groups use fields of the model itself, not of linked records.
- Names of customers, products and other records are matched as "contains".
- Amounts in different currencies are added without conversion; the report warns when that happens.
- Fiscal-year periods need the Invoicing app.
- Questions that are not saved are deleted after 90 days.

## Tests

The module's tests replace the AI with a simulated provider and need no key or internet connection. They cover the main
flow, access rights, record rules, several companies, limits, prompt injection and unusable AI answers.

## Usage reporting and update alerts

The app checks once a day for updates and critical fixes and shows them in *Ask Your Data > Updates & Alerts*. The daily report
contains an install ID, the Odoo address, company names and country, Odoo and app versions, user counts,
record counts for this app and an alert contact if you entered one. Never questions, answers, records, amounts, or your AI API key.
After an install or upgrade from Apps, an administrator is asked once for an email or phone number for update alerts
and set-up help. *Skip* sends no contact details and is not asked again. The daily report runs either way until you turn
it off on the same screen. Each administrator gets one to-do per new version, removed after the upgrade.
