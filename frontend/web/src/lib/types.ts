// Shapes the page reads: the dashboard API (GET /api/dashboard/*), the inlined snapshot,
// the /ask reply (docs/contracts.md) and the recorded answers written by scripts/recorded.mjs.

/** A named read-only query result: `rows` hold the query's columns; text values are raw server strings. */
export interface Panel<Row> {
  query: string;
  params: Record<string, unknown>;
  rows: Row[];
  /** "event" when months are payment months (paid_on, else invoice_date); absent means invoice months. */
  month_basis?: 'event' | 'invoice';
}

export type ReasonKind = 'amount_spike' | 'duplicate_invoice' | 'weekend_payment' | 'new_vendor_large' | 'split_payment';

export interface SummaryRow {
  model_version: string | null;
  scored_count: number;
  flagged_count: number;
  flagged_amount: number;
  flagged_companies: number;
  company_count: number;
  txn_count: number;
  total_amount: number;
  first_invoice_date: string;
  last_invoice_date: string;
  min_score: number;
}

export interface HeatmapRow { ticker: string; month: string; flagged_count: number; flagged_amount: number }

export interface FlagRow {
  txn_id: number;
  ticker: string;
  vendor_id: number;
  vendor_name: string;
  invoice_number: string;
  invoice_date: string;
  due_date: string;
  paid_on: string | null;
  amount: number;
  score: number;
  reasons: string[];
  /** One kind per reason, same order; a text that matches no rule is its own kind (the text). */
  reason_kinds: string[];
  /** Flagged invoices of that ticker (all when the panel has no ticker) before the limit. */
  total_rows: number;
}

export interface ReasonRow { reason_kind: string | null; invoice_count: number; flagged_amount: number }

/** start or end null = an open bound (the window runs from the data's first or to its last date). */
export interface WindowRow { window: 'train' | 'validation' | 'test'; start: string | null; end: string | null; invoices: number; flagged: number }

/** The windows panel; scored invoices in no window are no row: then "outside" counts them and "note" says so in one line. */
export interface WindowsPanel extends Panel<WindowRow> {
  outside?: { invoices: number; flagged: number };
  note?: string;
}

export interface ExhibitRow {
  txn_id: number;
  invoice_number: string;
  invoice_date: string;
  paid_on: string | null;
  amount: number;
  score: number | null;
  flagged: boolean;
  reason_kinds: string[];
}

export interface Exhibit {
  rule: string;
  anchor_txn_id: number;
  company: { ticker: string; name: string };
  vendor: { vendor_id: number; vendor_name: string };
  window_days: number;
  threshold: number | null;
  rows: ExhibitRow[];
  source: string;
}

export interface SummaryShape { totals: Panel<SummaryRow> }

export interface RedflagsShape {
  heatmap: Panel<HeatmapRow>;
  top_flags: Panel<FlagRow>;
  reasons: Panel<ReasonRow>;
  /** Optional: newer snapshots carry windows, exhibit, exhibit_note and top_by_kind; older ones lack them. */
  windows?: WindowsPanel;
  exhibit?: Exhibit | null;
  exhibit_note?: string;
  top_by_kind?: Partial<Record<ReasonKind, Panel<FlagRow>>>;
}

export interface SpendRow { sector: string; month: string; txn_count: number; total_amount: number }
export interface VendorRow {
  vendor_id: number; vendor_name: string; category: string; country: string;
  company_count: number; txn_count: number; total_amount: number; total_rows: number;
}
export interface LateRateRow {
  sector: string; month: string; invoice_count: number; paid_count: number; late_count: number; late_rate: number;
}
export interface DaysRow { days_from: number; days_to: number; invoice_count: number; total_amount: number }

export interface DataShape {
  spend_sector_month: Panel<SpendRow>;
  top_vendors: Panel<VendorRow>;
  late_rate: Panel<LateRateRow>;
  days_to_pay: Panel<DaysRow>;
}

export interface Claim {
  name: string;
  /** Shown verbatim; "TODO" with pending true means the final run has not produced it. */
  expected: string;
  source: string;
  readme: string | null;
  slide: string | null;
  pending: boolean;
}

export interface ResultsTable { source: string; title: string; columns: string[]; rows: string[][] }
export interface ResultsShape { claims: Claim[]; tables: ResultsTable[] }

export type Relation = 'operates_in_sector' | 'supplied_by' | 'pays_late_to' | 'shares_vendor_with';
export type NodeType = 'company' | 'vendor' | 'sector';
export interface KgNode { id: string; label: string; type: NodeType; sector?: string }
export interface KgEdge { source: string; target: string; relation: Relation; source_ref: string }
export interface KgShape { nodes: KgNode[]; edges: KgEdge[] }

export interface CompanyRow {
  ticker: string; company_name: string; sector: string; size_tier: string; vendor_count: number; txn_count: number;
  total_amount: number; unpaid_count: number; avg_days_to_pay: number | null; late_count: number; late_amount: number;
  flagged_count: number; flagged_amount: number; first_invoice_date: string | null; last_invoice_date: string | null;
}
export interface LatePaymentRow {
  ticker: string; vendor_id: number; vendor_name: string; late_count: number; avg_days_late: number;
  max_days_late: number; late_amount: number; total_rows: number;
}
export type VendorPaymentRow = Record<string, string | number | null>;

export interface CompanyShape {
  ticker: string;
  company: Panel<CompanyRow>;
  top_flags: Panel<FlagRow>;
  late_payments: Panel<LatePaymentRow>;
  vendors: Panel<VendorPaymentRow>;
}

export interface Shapes {
  summary: SummaryShape;
  redflags: RedflagsShape;
  data: DataShape;
  results: ResultsShape;
  kg: KgShape;
}
export type ShapeName = keyof Shapes;

export interface Snapshot extends Shapes {
  companies: Record<string, CompanyShape>;
  generated_at: string;
  code_version: string;
}

// ---- /ask (docs/contracts.md) ----
export type Source = 'rag' | 'sql' | 'anomaly' | 'kg';
export type Outcome = 'answered' | 'not_found' | 'refused' | 'clarify';
export interface Citation { id: string; source: Source; ticker: string | null; text: string }
export type ChartValue = string | number | null;
export interface ChartSpec {
  chart_type: 'bar' | 'line' | 'pie' | 'table';
  title: string;
  x_field: string | null;
  y_fields: string[];
  data: Record<string, ChartValue>[];
}
export type TraceStepName = 'plan' | 'rag' | 'sql' | 'anomaly' | 'kg' | 'write' | 'check' | 'chart';
export interface TraceStep { step: TraceStepName; ms: number; status: 'ok' | 'skipped' | 'failed' }
export interface AskResponse {
  answer: string;
  outcome: Outcome;
  citations: Citation[];
  chart: ChartSpec | null;
  route: Source[];
  latency_ms: number;
  mode: 'local' | 'cloud';
  warnings: string[];
  trace?: TraceStep[];
}

export type HealthStatus = 'up' | 'down';
export interface HealthReply {
  status: 'ok' | 'degraded';
  components: { llm: HealthStatus; qdrant: HealthStatus; postgres: HealthStatus };
}

// ---- recorded answers (src/data/recorded.json, written by scripts/recorded.mjs) ----
export type RecordedPart = 'citations' | 'chart' | 'trace' | 'latency';
export interface RecordedAnswer {
  /** Stable id: "sample:<file stem>", "core:<question id>" or "kg:<question id>". */
  id: string;
  group: 'sample' | 'benchmark' | 'kg';
  /** Question kind: tenk, sql, anomaly (benchmark and samples) or the KG relation. */
  kind: string;
  question: string;
  ticker: string | null;
  /** Short commit the answer was recorded at, or null when no file states it. */
  commit: string | null;
  /** UTC date "YYYY-MM-DD" the answer was recorded, or null when no file states it. */
  recorded_at: string | null;
  /** Repository path the answer was read from. */
  source: string;
  answer: string;
  outcome: string;
  route: string[];
  warnings: string[];
  latency_ms: number | null;
  /** Citations with their text; empty when the source file holds only the cited ids (a runs.csv row without its reply line). */
  citations: Citation[];
  cited_ids: string[];
  chart: ChartSpec | null;
  /** The step trace with its recorded times, only when the source file holds one (then 'trace' is not in not_recorded). */
  trace?: TraceStep[];
  /** Parts the source file does not hold; the card says "not recorded" for each. */
  not_recorded: RecordedPart[];
}

export interface Recorded {
  answers: RecordedAnswer[];
  /** README "Known limitations" bullets: the bold lead as title, the rest as text, Markdown markers removed. */
  limits: { title: string; text: string }[];
}
