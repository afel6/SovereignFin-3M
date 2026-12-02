# M6 Streamlit dashboard

From the repository root, install the locked groups and start the official mock API:

```sh
uv sync --locked --group ui --group dev
uv run uvicorn orchestrator.mock_server:app --port 8000
```

In a second terminal at the repository root:

```sh
uv run streamlit run frontend/app.py
```

Open http://127.0.0.1:8501. The dashboard uses `SF_API_BASE` when set, otherwise
`http://127.0.0.1:8000`. The mock returns canned answers and sample data. To exercise
a different API instance, set `SF_API_BASE` in the dashboard process environment.

- In Cloud mode, ask “What was revenue in 2023?” for citations and a reply without a chart.
- Ask “Which invoices are late?” for a bar chart. Open its **Data table** to read the source rows.
- Ask “What anomalies were found?” for a table. The mock also includes a warning about sample scores.
- In Local mode, the mock reports that Local is not configured.
- The chart panel also supports line and pie data from the API. The standard mock has no line
  or pie responses, so tests supply those shapes through the shared API model.
- A table is available even when a series has no plottable values. A column that mixes text and
  numbers, holds a number above 9007199254740991 (beyond browser-safe precision), or has a name the
  table grid reserves (`_index`, or one that starts with `_pos:`) is shown as text; other number
  columns show every digit as sent.
- The table shows a line break inside a cell as a space; double-click the cell to read its lines.
- A pie draws only numbers above zero, and a note under it says when it leaves values out.
- A field named like a built-in JavaScript object property, such as `constructor`, gets no axis,
  legend or pie title, because the chart cannot draw that text. Hovering a mark and the data table
  still show the name.

Run the offline dashboard tests and repository gate:

```sh
uv run pytest frontend/tests
uv run python scripts/gate.py
```
