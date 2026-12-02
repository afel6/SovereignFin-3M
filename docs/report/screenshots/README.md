# Screenshots of the working system (report section 5.12)

Except `streamlit-dashboard.png` (see its row), taken on 2026-11-30 from the live system: the API on 127.0.0.1:8000 (README, "Run it from scratch", step 5)
with the PostgreSQL and Qdrant containers running, in a fresh headless Chrome profile at 1280x720 CSS pixels
(1920x1080 PNG), dark colour scheme. The questions and the checks of their answers are listed in the video
footage log kept with the video work.

The page's own headline, "2,512 invoices flagged as possible fraud", overstates what the flags are: they are
rank-score flags on synthetic data, 71% of them in-sample (the band under the headline says so). A caption for
`app-home-red-flags.png` should say that, or use `red-flags-heatmap-and-reasons.png` instead.

| File | What it shows |
|---|---|
| `app-home-red-flags.png` | The app page at `/app`, first tab (Red flags): headline counts, Exhibit A (five invoices in four days, each just under the $10,000 approval limit) and the start of the company-by-month heatmap |
| `red-flags-heatmap-and-reasons.png` | Red flags tab: flagged invoices by company and event month, and why invoices were flagged |
| `red-flags-top-flags-filtered.png` | Red flags tab: the top red flags table filtered to "Split just under the approval limit", with amount, dates, score and reason per invoice |
| `agent-answer-with-citations.png` | Agent tab: a 10-K question about Alphabet's 2023 operating cash flow, the step trace (plan, rag, write, check) with timings, the answer ($101,746 million) and its citation |
| `agent-erp-answer-with-chart.png` | Agent tab, scrolled to the end of the reply to the database question "Which vendors invoiced Hilton Worldwide Holdings Inc. the largest total amounts in 2023?" (the question and answer text are above the frame): the citations of the named read-only query `vendor_payments` and its bar chart. The bars are the totals of invoices dated 2023, paid or not; the app titles this chart "Payments by vendor (synthetic ERP data)" |
| `knowledge-graph-hilton.png` | Knowledge graph tab: the 3D graph of facts around Hilton Worldwide Holdings Inc. and the selected node's facts |
| `agent-knowledge-graph-answer.png` | Agent tab: a sector question answered from a knowledge-graph fact and a 10-K passage, with both citations |
| `data-tab.png` | Data tab: spend by sector over time and the other data panels |
| `evidence-tab.png` | Evidence tab: how the system works (question, supervisor, the four tools, write, check, answer) and the known limits |
| `recorded-answers-explorer.png` | The recorded-answers explorer (`frontend/explorer/index.html`, opened from disk): a recorded 10-K answer with its cited passage |
| `streamlit-dashboard.png` | The Streamlit dashboard (`frontend/app.py`, merged in PR #14; main at 43b4dbb), taken on 2026-12-01 in a fresh headless Chrome profile at 1280x800 CSS pixels (1280x800 PNG), dark colour scheme, against the mock API `orchestrator.mock_server`, not the live system: Cloud mode, the question "What was revenue in 2023?", the mock's sample answer (marked illustrative) with its two sources, and the API connection panel |
