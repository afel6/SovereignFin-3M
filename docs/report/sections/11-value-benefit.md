# 5.11 Value and Benefit Analysis

This section prices the system for an organisation that would adopt it. Every amount, step and assumption below
is copied by script from `docs/report/calc/out/value.md`, which one command writes from
`docs/report/calc/inputs/value.json`: `uv run --no-sync python -m docs.report.calc.build`. All amounts are in USD
over 5 years.

**Base case and how far it can move.** The base case gives an NPV of 83,242 USD, an ROI of 50.5 % and a
payback of 2.97 years. Beside it stand the break-even, 1.39 fraud cases a year (the base case assumes
2, a team estimate), and two stress cases: benefits 30 % lower give an NPV of -37,690 USD,
and the development cost of the measured code size gives -650,138 USD.

The reference organisation is a model built on the project's synthetic ERP data, not a real client:

<!-- copied from ../calc/out/value.md, block introduction; copy again after a calc rebuild -->

All amounts are in USD. Reference organisation: team estimate: a finance and audit analytics team of 5 analysts that answers questions on the 10-K filings and monitors the supplier payments of the 69 companies in the synthetic ERP database (data/companies.csv and data/transactions.csv from python -m data_pipeline.synth: 149,286 invoices dated 2022 to 2023, USD 1,265.8 million in total, about USD 633 million a year).

<!-- end of copied block -->

## Development and operating costs

### Development cost

The development effort is the intermediate COCOMO estimate on the function-point size, 17.73
person-months (5.5), priced at the median annual wage of US software developers [33].
COCOMO 81 models a conventional team that works without AI tools. The real project took 13 calendar
days because the team worked in parallel with AI coding agents (5.5). This figure is therefore what an
organisation would pay a conventional team to build the same functions; it is not what this project spent.

### Operating costs

The yearly costs are maintenance (a share of the development cost, team estimate), electricity for one PC that
runs all day, priced at the US commercial-sector average [34], and the LLM API. The default
provider is free, but the base case prices every call at a paid OpenAI-compatible model [35],
so the value does not depend on a free offer staying available. The hardware is one PC, bought in year 0.

<!-- copied from ../calc/out/value.md, block "Development and operating costs"; copy again after a calc rebuild -->

Effort basis: fpa (team estimate: the cost uses the intermediate COCOMO effort on the size from function points (KLOC a), because functional size is what an organisation would plan from; the measured code (KLOC b) also holds input checks, error handling and data validation beyond that size, so it is shown as a stress case in the sensitivity table).

Monthly rate = 135,980 / 12 = 11,331.67 USD.

Development cost = 17.72628 PM × 11,331.67 = 200,868 USD (year 0), plus hardware 1,500 USD.

Maintenance = 0.15 × 200,868 = 30,130 USD a year.

Electricity = 120 W × 8760 h / 1000 × 0.1427 = 1,051.2 kWh × 0.1427 = 150.01 USD a year.

LLM API = 24000 questions × 2 calls × (3000 × 0.75 + 400 × 4.5) / 1,000,000 = 194.40 USD a year at the paid fallback price (free tier: 0 USD). team estimate: the base case prices every call at the paid fallback, so the value does not depend on a free offer staying available.

<!-- end of copied block -->

## Tangible and intangible benefits

### Tangible benefits

Two benefits are counted in money. Analyst time saved is priced at the median hourly pay of accountants and
auditors [36]. Fraud loss avoided uses the median loss per occupational fraud case
with and without proactive data monitoring from the ACFE report [37] (page 40, as recorded in the
assumption table below). The number of cases a year and the share credited to the system are team estimates. In
the first year only half of the benefit is counted, while analysts learn the system.

<!-- copied from ../calc/out/value.md, block "Tangible benefits"; copy again after a calc rebuild -->

Analyst time = 5 analysts × 4 h/week × 48 weeks × 40.23 USD/h = 960 h × 40.23 = 38,621 USD a year.

Fraud loss avoided = 2 cases × (150,000 − 70,000) × 0.5 = 80,000 USD a year.

Share of the full benefit in years 1 to 5: 0.5, 1, 1, 1, 1.

<!-- end of copied block -->

### Intangible benefits

These benefits are real but are not given a money value, so they are left out of the NPV:

<!-- copied from ../calc/out/value.md, block "Intangible benefits"; copy again after a calc rebuild -->

- Data privacy: the database, scores and knowledge graph run on the organisation's own PC; only the question and the selected evidence go to the hosted LLM, and local mode, when configured, keeps those on the PC too, which supports KVKK (Law No. 6698) duties for personal data in supplier records
- Traceable answers: every answer cites the filing passage, ledger rows or scores it used, so an auditor can check it
- Consistent answers: the same question gets the same routing and the same named queries, unlike ad-hoc spreadsheet work
- Earlier detection: proactive data monitoring is linked to 44% faster fraud detection (ACFE 2026, p. 41: 9 months against 16)
- Faster onboarding: new analysts can ask questions in plain language instead of learning the schema and SQL
- Reproducible evidence: verify.py recomputes the headline evaluation numbers from committed files

<!-- end of copied block -->

## Cost–benefit table

The table lists every cost and benefit by year. Year 0 holds the one-off costs; years 1 to 5 hold the
yearly costs and the benefits. Net = total benefits − total costs; DF is the discount factor 1 / (1 + r)^t with
r = 0.0934; PV = net × DF; the cumulative net adds the undiscounted net of each year.

<!-- copied from ../calc/out/value.md, block "Cash-flow table"; copy again after a calc rebuild -->

| Year | Development | Hardware | Maintenance | Electricity | LLM API | Total costs | Analyst time | Fraud loss avoided | Total benefits | Net | DF = 1/(1+r)^t | PV | Cumulative net |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 200,868 | 1,500 | 0 | 0 | 0 | 202,368 | 0 | 0 | 0 | -202,368 | 1.0000 | -202,368 | -202,368 |
| 1 | 0 | 0 | 30,130 | 150 | 194 | 30,475 | 19,310 | 40,000 | 59,310 | 28,836 | 0.9146 | 26,373 | -173,533 |
| 2 | 0 | 0 | 30,130 | 150 | 194 | 30,475 | 38,621 | 80,000 | 118,621 | 88,146 | 0.8365 | 73,730 | -85,386 |
| 3 | 0 | 0 | 30,130 | 150 | 194 | 30,475 | 38,621 | 80,000 | 118,621 | 88,146 | 0.7650 | 67,432 | 2,760 |
| 4 | 0 | 0 | 30,130 | 150 | 194 | 30,475 | 38,621 | 80,000 | 118,621 | 88,146 | 0.6997 | 61,672 | 90,906 |
| 5 | 0 | 0 | 30,130 | 150 | 194 | 30,475 | 38,621 | 80,000 | 118,621 | 88,146 | 0.6399 | 56,404 | 179,052 |

<!-- end of copied block -->

DF is printed to four decimal places, while PV is computed with the unrounded factor, so recomputing a PV from the
printed DF can differ by a few dollars.

## NPV, ROI and payback period, with every calculation step and every assumption shown

### Assumptions

Every input is listed with its value, unit and source. A row whose source starts with "team estimate" is the
team's own estimate, with its reason; every other row names its source: a published source, the project README
(free_tier) or the calendar (hours_per_year, 24 h × 365 days). The published sources are cited as follows:
the discount rate [38], the developer salary [33], the electricity price [34], the LLM token prices [35], the analyst hourly
rate [36] and the fraud losses [37].

<!-- copied from ../calc/out/value.md, block "Assumptions"; copy again after a calc rebuild -->

| Assumption | Value | Unit | Source |
|---|---|---|---|
| years | 5 | years | team estimate: the planning horizon for the system before a major rebuild of its models and data; benefits and costs after year 5 are left out |
| discount_rate | 0.0934 | per year | A. Damodaran, Cost of Equity and Capital (US), January 2026, row Software (System & Application), cost of capital 9.34%, https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/wacc.html |
| hardware | 1500 | USD once, in year 0 | team estimate: one desktop PC with 32 GB RAM that runs PostgreSQL, Qdrant and the API |
| maintenance_share | 0.15 | share of the development cost per year | team estimate: fixes, dependency updates, data refresh and model re-training |
| power | 120 | W average, 24 h a day | team estimate: average draw of a desktop PC running the stack all day |
| hours_per_year | 8760 | h | 24 h x 365 days |
| electricity_price | 0.1427 | USD per kWh | U.S. Energy Information Administration, Electric Power Monthly, Table 5.6.A, U.S. total commercial sector, September 2026: 14.27 cents per kWh, https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_5_6_a |
| realisation | [0.5, 1, 1, 1, 1] | share of the full benefit in years 1 to 5 | team estimate: half of the benefit in the first year while analysts learn the system |
| annual_salary | 135980 | USD per year | U.S. Bureau of Labor Statistics, Occupational Outlook Handbook, Software Developers: median annual wage USD 135,980 in May 2025, https://www.bls.gov/ooh/computer-and-information-technology/software-developers.htm |
| free_tier | 0 | USD | the default provider is the NVIDIA build API with a free key (README, Run it from scratch) |
| questions_per_year | 24000 | questions | team estimate: 5 analysts x 20 questions a day x 240 working days |
| calls_per_question | 2 | LLM calls | team estimate: one planning call and one answer-writing call per question |
| input_tokens | 3000 | tokens per call | team estimate: the question plus the evidence passages and rows |
| output_tokens | 400 | tokens per call | team estimate: a short cited answer; the client caps output at 1024 tokens (orchestrator/llm.py:44) |
| input_price | 0.75 | USD per 1M input tokens | OpenAI API pricing, Standard tier, gpt-5.4-mini, https://developers.openai.com/api/docs/pricing (an OpenAI-compatible endpoint the client supports) |
| output_price | 4.5 | USD per 1M output tokens | OpenAI API pricing, Standard tier, gpt-5.4-mini, https://developers.openai.com/api/docs/pricing |
| analysts | 5 | analysts | team estimate: the reference organisation |
| hours_saved_per_week | 4 | h per analyst per week | team estimate: filing look-ups and ledger reports that take 10 to 20 minutes by hand are answered in seconds |
| weeks_per_year | 48 | weeks | team estimate: 52 weeks minus leave and holidays |
| hourly_rate | 40.23 | USD per hour | U.S. Bureau of Labor Statistics, Occupational Outlook Handbook, Accountants and Auditors: 2025 median pay USD 40.23 per hour, https://www.bls.gov/ooh/business-and-financial/accountants-and-auditors.htm |
| fraud_cases_per_year | 2 | cases | team estimate: occupational fraud cases a year across the 69 synthetic companies whose supplier payments the system scores; the NPV turns negative below the break-even count printed in value.md |
| median_loss_without_monitoring | 150000 | USD per case | ACFE, Occupational Fraud 2026: A Report to the Nations, p. 40: median loss without proactive data monitoring/analysis USD 150,000, https://www.acfe.com/fraud-resources/report-to-the-nations |
| median_loss_with_monitoring | 70000 | USD per case | ACFE, Occupational Fraud 2026: A Report to the Nations, p. 40: median loss with proactive data monitoring/analysis USD 70,000 (53% lower) |
| attribution | 0.5 | share of the loss reduction credited to the system | team estimate: the system is one of several controls and analysts still review every flag |
| discount_rates | [0.05, 0.0934, 0.15] | per year | team estimate: a low rate, the base rate and a high rate for a risky software project |
| benefit_factors | [1.0, 0.7] | share of the base benefits | team estimate: a stress case with benefits 30% lower than the base case |

<!-- end of copied block -->

### Formulas

- NPV = Σ (B_t − C_t) / (1 + r)^t for t = 0 to 5, where B_t and C_t are the total benefits and total
  costs of year t and r = 0.0934.
- ROI = (Σ B_t − Σ C_t) / Σ C_t over all years, undiscounted, the headline figure; the same ratio on present values
  is shown beside it.
- Payback = y + |cumulative net at the end of year y| / net cash flow of year y + 1, where y is the year before
  the first year whose cumulative net is at least zero.

### Calculation

<!-- copied from ../calc/out/value.md, block "NPV, ROI and payback"; copy again after a calc rebuild -->

NPV = Σ net_t / (1 + r)^t, t = 0 to 5, r = 0.0934 = -202,368 + 26,373 + 73,730 + 67,432 + 61,672 + 56,404 = 83,242 USD (each term is rounded to the dollar; the total adds the unrounded terms).

ROI = (total benefits − total costs) / total costs = (533,794 − 354,742) / 354,742 = 50.5 %.

ROI on present values = (403,108 − 319,866) / 319,866 = 26.0 %.

Payback = 2 + |cumulative net at year 2| / net cash flow of year 3 = 2 + 85,386 / 88,146 = 2.97 years.

Break-even: other inputs unchanged, NPV = 0 at 1.39 fraud cases a year.

<!-- end of copied block -->

### Sensitivity

The table repeats the calculation for three discount rates, two benefit levels and two cost bases.

<!-- copied from ../calc/out/value.md, block "Sensitivity"; copy again after a calc rebuild -->

Basis fpa = development cost from KLOC (a); measured = from KLOC (b). Benefit 70 % is the stress case with benefits 30 % lower.

| Cost basis | Discount rate | Benefit | NPV | ROI | Payback |
|---|---|---|---|---|---|
| fpa | 5.00 % | 100 % | 122,772 | 50.5 % | 2.97 years |
| fpa | 5.00 % | 70 % | -14,352 | 5.3 % | 4.64 years |
| fpa | 9.34 % | 100 % | 83,242 | 50.5 % | 2.97 years |
| fpa | 9.34 % | 70 % | -37,690 | 5.3 % | 4.64 years |
| fpa | 15.00 % | 100 % | 41,537 | 50.5 % | 2.97 years |
| fpa | 15.00 % | 70 % | -62,281 | 5.3 % | 4.64 years |
| measured | 5.00 % | 100 % | -643,638 | -54.3 % | not reached in 5 years |
| measured | 5.00 % | 70 % | -780,762 | -68.0 % | not reached in 5 years |
| measured | 9.34 % | 100 % | -650,138 | -54.3 % | not reached in 5 years |
| measured | 9.34 % | 70 % | -771,070 | -68.0 % | not reached in 5 years |
| measured | 15.00 % | 100 % | -656,756 | -54.3 % | not reached in 5 years |
| measured | 15.00 % | 70 % | -760,574 | -68.0 % | not reached in 5 years |

<!-- end of copied block -->

### Reading the result

The base case is positive: an NPV of 83,242 USD, an ROI of 50.5 % and a payback of 2.97 years. It rests
on two estimates. The first is the number of fraud cases a year: the base case assumes 2, and the
NPV is zero at 1.39. The second is the cost basis: with the development cost of the measured code size the NPV
is -650,138 USD and the payback is not reached in 5 years. With benefits 30 % lower the NPV is
-37,690 USD. Every row of the sensitivity table with benefits at 70 % or with the measured cost basis is
negative. The case is therefore worth testing in a pilot before a full roll-out, and the fraud count and the
analyst time saved are the two numbers that pilot should measure.

## What value the system creates, and for whom

| Who | Value created | How it shows |
|---|---|---|
| Financial analysts (SH-1) | Answers to questions on 10-K filings and on the ledger in one place, in plain English and without SQL, each with citations to check | Analyst time saved, 960 hours a year for the reference team, worth 38,621 USD a year (team estimate of the hours) |
| Internal auditors and risk reviewers (SH-2) | Invoices ranked by anomaly score with their reasons, a company-by-month heatmap and a page per company, so review starts with the riskiest invoices | Earlier detection: proactive data monitoring is linked to 44% faster fraud detection (ACFE); in this project the ledger and its anomalies are synthetic |
| Adopting organisation (SH-3) | Lower fraud losses, a low running cost on one PC, and data that stay on its own machine | Fraud loss avoided, 80,000 USD a year (team estimate); NPV 83,242 USD in the base case (zero at 1.39 fraud cases a year; -37,690 USD with benefits 30 % lower; -650,138 USD with the cost of the measured code size) |
| Vendors and payees in the records (SH-4) | Their records stay on the organisation's machine and are only read, never changed by a question | Only the question and its selected evidence reach the hosted LLM; read-only named queries (NFR-04, NFR-05) |
| Course instructor and other evaluators (SH-6) | Results that can be checked without trust | `python verify.py` recomputes the headline claims from committed files (FR-19) |

The value is largest for a team that already reviews supplier payments and answers questions from filings: it
saves their time and moves fraud review to the riskiest invoices first. All money benefits are estimates for a
reference organisation built on synthetic data; none was measured with real users or real ERP records, which is
why the break-even and the stress cases are shown beside the base case.
