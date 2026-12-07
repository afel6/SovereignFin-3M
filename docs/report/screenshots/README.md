# Screenshots of the working system (report section 5.12)

Except `streamlit-dashboard.png` (see its row), taken on 2026-11-30 from the live system: the API on 127.0.0.1:8000 (README, "Run it from scratch", step 5)
with the PostgreSQL and Qdrant containers running, in a fresh headless Chrome profile at 1280x720 CSS pixels
(1920x1080 PNG), dark colour scheme. The questions and the checks of their answers are listed in the video
footage log kept with the video work.

The `console-*.png` files are not from the live system either: they were taken on 2026-12-07 from the public
GitHub Pages copy of the finance Console, <https://afel6.github.io/SovereignFin-3M/finance/>, which has no server
behind it (figures read once from the demo database, fixed demo answers). That copy was the same file as
`frontend/finance-preview/index.html` at 966e6f8, and the app page it frames the same as
`frontend/web/dist/index.html`. Their rows give the address and settings of each.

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
| `console-overview.png` | The finance Console's Overview page, <https://afel6.github.io/SovereignFin-3M/finance/#/overview>, taken on 2026-12-07 with puppeteer-core 25.19.0 and headless Chromium 156.0.8078.4 in a fresh profile at 1280x720 CSS pixels and device scale factor 1.5 (1920x1080 PNG), dark colour scheme, scrollbars hidden: the preview line ("figures read once from the demo database ... as of 31 Dec 2023; not connected to a server"), the side menu (Overview, Cash and payables, Vendors and spend, Exceptions 94, Knowledge graph, Ask), the headline "The group owes $78.3M on 9,371 invoices; $47.9M falls due within 30 days and $5.7M is past due.", what falls due in 7 and 30 days and what is past due, and cash out by week (the heaviest week starts 21 Jan: $13.0M on 1,469 invoices) |
| `console-case-page.png` | Console, Exceptions, one case page, <https://afel6.github.io/SovereignFin-3M/finance/#/exceptions/121286>, taken on 2026-12-07 with the settings of `console-overview.png`: invoice A00832 from Irwin-Wallace to Peloton, a split payment of $9,970.68 paid on 9 Oct 2023, and, against the $10,000 approval limit, the invoices from that vendor within 30 days of it (5 invoices in 4 days add up to $47,489, each just under the limit; 14 in all, the list runs on below the frame). None of the Console's cases is a Hilton invoice |
| `console-knowledge-graph.png` | Console, Knowledge graph page, <https://afel6.github.io/SovereignFin-3M/finance/#/graph>, scrolled to show the whole frame, taken on 2026-12-07 with the settings of `console-overview.png` and WebGL drawn in software (`--use-angle=swiftshader`): the heading "Companies, their vendors and the facts that link them" and the embedded interactive graph, the app page's graph-only view (<https://afel6.github.io/SovereignFin-3M/app/?view=graph&theme=dark#graph>), drawn in 3D around the company it opens on, Electronic Arts Inc., with the fact counts (Supplied by: 4,138; Pays late to: 194; Shares a vendor with: 2,046; Operates in sector: 69) and the selected node's facts |
| `console-ask-recorded.png` | Console, Ask page, <https://afel6.github.io/SovereignFin-3M/finance/#/ask?q=hilton>, scrolled to the question, taken on 2026-12-07 with the settings of `console-overview.png`: the question "Which companies share vendors with Hilton?" and the page's fixed answer to it, labelled "Recorded demo answer" (on GitHub Pages no question is sent anywhere; the page draws the answer from its own data): "39 companies share at least 8 vendors with Hilton.", with its figure (Electronic Arts 15; DaVita, Hasbro and Procter & Gamble 12). The "Sources shown" row (Knowledge graph, synthetic demo) is below the figure, half hidden under the question box: at this size the question and the sources do not fit in one view |
