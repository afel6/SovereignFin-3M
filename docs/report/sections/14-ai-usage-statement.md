# 5.14 AI Usage Statement

## A table that states, for every report section and for the software, whether AI tools were used, which tool, for what purpose, and who in the group checked the output (see Section 9).

The group used AI tools in every part of this project and declares each use below, in the format
that Section 9 of the project announcement sets. Five named tools were used; the contributor
modules of six pull requests (#4, #5, #6, #11, #14 and #16) were also written with a coding agent whose
name the contributors did not disclose, written "tool not disclosed by the contributor" in the
"Software – source code", "Software – UI design" and "Software – tests" rows:

- **Claude Code** (Anthropic), a coding assistant. It ran several specialised agents side by side,
  for example one for documentation, one for the calculations, one for the diagrams, one for the
  user interface and one for testing, each working from a written task.
- **Codex** (OpenAI), used as an independent reviewer: it graded the repository from a separate
  copy; pull request #14 also states that Codex exercised its dashboard in Chrome against the mock
  server, and pull request #16 that Codex operated Chrome with the mock server and checked bar and
  table responses of its chart panel.
- **GitHub Copilot**, its coding agent, which GitHub lists as co-author of commits in pull
  requests #8 and #10 (both closed, not merged): the fix of #10 with its tests went into #6 unchanged
  (commit 99dce41), and one test of #8 went into #5 unchanged (in commit ffe9cff).
- **Kokoro**, an open text-to-speech model, which speaks the narration of the video.
- **Fable 5.2** (Anthropic), a Claude model run through Claude Code as an independent mock
  grader: it graded the whole submission against the course brief (every report section 5.1 to
  5.13, the software in a fresh clone of the repository, and the slides and video), and the group
  then fixed what it found. It is the last tool in every row of the table, where its purpose
  reads "independent mock grading against the course brief".

AI output was checked in two steps. First, by tools wherever a check exists: the test suites,
the lint and coverage gate, `python verify.py`, the calculation tests that pin every formula
(every effort, schedule, cost, value and decision-matrix number in the report is copied from the
calculation outputs, never retyped), and a DOI or official-page lookup for every reference. Then
by the student named in the last column, who reviewed and verified that part.

| Report section / part | AI used? (Yes/No) | Tool(s) | Purpose of use | Reviewed by (student) |
|---|---|---|---|---|
| 5.1 Executive Summary | Yes | Claude Code; Fable 5.2 | Drafting the one-page summary from the other sections; its effort, schedule, value and decision-matrix numbers are copied by script from the calculation outputs, and its measured results come from the evaluation result files and test runs named beside them. Independent mock grading against the course brief. | {{reviewed_by:5.1}} |
| 5.2 Problem Definition, Scope and Stakeholders | Yes | Claude Code; Fable 5.2 | Drafting the problem statement, objectives, scope and stakeholder analysis from the repository's own documents. Independent mock grading against the course brief. | {{reviewed_by:5.2}} |
| 5.3 Academic Literature Review | Yes | Claude Code; Fable 5.2 | Literature search, summarising the papers and market products, drafting the review, and checking every reference's DOI or official page for its title, authors, venue and year (three separate checks). Independent mock grading against the course brief. | {{reviewed_by:5.3}} |
| 5.4 Fact-Finding and Requirements Analysis | Yes | Claude Code; Fable 5.2 | Drafting the document-review evidence, the fishbone causes and the functional and non-functional requirements; writing the script that draws the fishbone diagram. Independent mock grading against the course brief. | {{reviewed_by:5.4}} |
| 5.5 Software Process Model and Project Management | Yes | Claude Code; Fable 5.2 | Writing and testing the calculation code for Function Point Analysis, COCOMO, the WBS, PERT and the Gantt chart, dating the activities from the git history, and drafting the text. Independent mock grading against the course brief. | {{reviewed_by:5.5}} |
| 5.6 Analysis Models | Yes | Claude Code; Fable 5.2 | Drafting the use case descriptions, user stories and data flow tables; writing the PlantUML and matplotlib sources of the use case, activity and data flow diagrams; the decision-table rule reduction is computed by the calculation code. Independent mock grading against the course brief. | {{reviewed_by:5.6}} |
| 5.7 Software Design | Yes | Claude Code; Fable 5.2 | Writing the PlantUML sources of the class, sequence, state machine, component and deployment diagrams from the code; finding the design patterns the code uses, with file and line; drafting the text. Independent mock grading against the course brief. | {{reviewed_by:5.7}} |
| 5.8 Technical Architecture | Yes | Claude Code; Fable 5.2 | Drawing the architecture diagram; drafting the technology stack, data model, API and security text from the repository's contracts and code; summarising the KVKK (Law No. 6698) rules that apply. Independent mock grading against the course brief. | {{reviewed_by:5.8}} |
| 5.9 Alternative Approaches | Yes | Claude Code; Fable 5.2 | Drafting the alternative architectures with their advantages and disadvantages; the weighted decision matrix is computed by the calculation code from scored inputs. Independent mock grading against the course brief. | {{reviewed_by:5.9}} |
| 5.10 Feasibility Analysis | Yes | Claude Code; Fable 5.2 | Drafting the operational, technical, legal, schedule and economic feasibility analyses; the schedule and cost figures are copied from the calculation outputs. Independent mock grading against the course brief. | {{reviewed_by:5.10}} |
| 5.11 Value and Benefit Analysis | Yes | Claude Code; Fable 5.2 | Writing and testing the cost, benefit, NPV, ROI and payback code; finding and checking the published source of each assumption, with team estimates marked as such; drafting the text. Independent mock grading against the course brief. | {{reviewed_by:5.11}} |
| 5.12 Implementation and Testing | Yes | Claude Code; Fable 5.2 | Taking the screenshots of the running application with a scripted headless browser; choosing the test cases from the existing test suites; running the suites; drafting the text and the run instructions. Independent mock grading against the course brief. | {{reviewed_by:5.12}} |
| 5.13 Team Roles and Contribution Matrix | Yes | Claude Code; Fable 5.2 | Drafting the table template and its introduction; the names, student IDs, course sections, roles and contributions in the table come from the group members. Independent mock grading against the course brief. | {{reviewed_by:5.13}} |
| Software – source code | Yes | Claude Code; Codex; GitHub Copilot; tool not disclosed by the contributor (PR #4, #5, #6, #11, #14, #16); Fable 5.2 | Claude Code wrote most of the code (data pipeline, retrieval, database queries, anomaly models, knowledge graph, question-answering graph, HTTP API), debugged it and reviewed it with separate review agents. The contributor modules of pull requests #4, #5, #6 and #11, and the dashboard code of pull requests #14 and #16 (see the UI design row), were written with a coding agent, as each pull request states; the review fixes of #14 and #16 and the maintainer's commits by afel6 in #4 (17, 5880f13 to 5d6eaca), #6 (two of three besides a merge from main, cd5ff3c and f470e0d), #11 (seven, 88d6fc7 to 2ab5851) and #12 (all five, 9e5d0a6 to 1111da8) were written with Claude Code; the third in #6 (99dce41) is the fix of #10, co-authored by GitHub Copilot, taken unchanged. Codex graded the repository as an independent reviewer. Independent mock grading against the course brief. | {{reviewed_by:source code}} |
| Software – UI design | Yes | Claude Code; Codex; tool not disclosed by the contributor (PR #14, #16); Fable 5.2 | Claude Code: choosing the visual identity (colour and type tokens, light and dark themes), layouts, motion and accessibility rules; building the app page, the fallback dashboard and the recorded-answers explorer. Pull request #14 (dashboard chat, history, Cloud or Local mode and health panel) states that a coding agent generated its Streamlit implementation, styling and AppTests, and that Codex exercised that scope in Chrome against the mock server. Pull request #16 (chart panel: bar, line, pie and table charts with data tables) states that a coding agent generated its chart renderer, its hook into the dashboard, six tests and the setup documentation; that Codex operated Chrome with the mock server and checked bar and table responses, the chart title and the source rows, while a local test proxy supplied line and pie variants whose data tables were opened in Chrome; and that no contributor manual verification of that revision was reported. A later comment by the contributor says that the charts were checked in Chrome. Claude Code wrote the review fixes of #14 (eleven commits by afel6, bda88d0 to ea8b971) and #16 (seven commits by afel6, 196f7d9 to 7f65549). Independent mock grading against the course brief. | {{reviewed_by:UI design}} |
| Software – tests | Yes | Claude Code; GitHub Copilot; tool not disclosed by the contributor (PR #4, #5, #6, #11, #14, #16); Fable 5.2 | Writing the Python test suites, the core safety cases and the app page's tests, and running them. The contributors' tests in pull requests #5, #6, #11 and #14 and the contributor's six tests in #16 were written with a coding agent, as those pull requests state; pull request #4, which adds the contributor's own tests, states that it was generated with a coding agent. Claude Code wrote the tests added with the review fixes of #14 and #16 and the test changes in the maintainer's commits by afel6, merges from main aside (15 of the 17 in #4, the one in #5, two of the three in #6, six of the seven in #11 and all five in #12), except one test in #5 (`test_unavailable_with_non_json_detail`); that test and the tests of the third commit in #6 (99dce41) were taken unchanged from #8 and #10, co-authored by GitHub Copilot. Independent mock grading against the course brief. | {{reviewed_by:tests}} |
| Presentation and video | Yes | Claude Code; Kokoro; Fable 5.2 | Drafting the slides, whose analysis and design slides show the report's diagrams and copy their numbers and tables by script from the calculation outputs; writing the video storyboard and narration; recording the demo footage from the running application with a scripted browser; building the video with numbers taken from the calculation outputs. Kokoro speaks the narration. Independent mock grading against the course brief. | {{reviewed_by:presentation and video}} |

Sections 5.14 and 5.15 were also drafted with Claude Code; every reference in 5.15 was checked
against its DOI or official proceedings page. The application itself calls a large language model
(the NVIDIA build API) to plan and write its answers; that is part of the product, described in
5.8, not a use of AI to produce this work.
