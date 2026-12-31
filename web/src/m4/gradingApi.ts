// Milestone 9 API client: grading candidates, centering inspector, decisions, profitability.
import { ApiError } from "./api";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j);
    } catch {
      /* not json */
    }
    throw new ApiError(r.status, msg);
  }
  return r.json();
}

export type SideName = "left" | "right" | "top" | "bottom";
export const SIDE_NAMES: SideName[] = ["left", "right", "top", "bottom"];
export type Frac = Partial<Record<SideName, number>>;
export type Layout = "standard" | "ereader";
export const PAIRS: Record<Layout, [SideName, SideName][]> = {
  standard: [["left", "right"], ["top", "bottom"]],
  ereader: [["left", "bottom"], ["top", "right"]],
};

export interface Axis {
  status: "measured" | "abstained";
  ratio?: string;
  first_pct?: number;
  worst_pct?: number;
  uncertainty_pts?: number;
  why?: string;
  widths_mm?: Record<string, number | null>;
  widths_px?: Record<string, number | null>;
  method?: string;
  samples?: Record<string, number | null>;
  confidence_score?: number;
}

export interface Border {
  measured: boolean;
  width_mm?: number;
  width_px?: number;
  sigma_mm?: number;
  agree?: number;
  strips?: number;
  why?: string;
  manual?: boolean;
  method?: string;
  clean_strips?: number;
  text_strips?: number;
  line_support_mm?: number;
  samples?: { at: number; state: "used" | "rejected" | "text" | "no_edge" | "found"; mm?: number }[];
}

export interface SideMeasure {
  status: "measured" | "abstained";
  why?: string;
  source?: "automatic" | "manual";
  dpi?: number;
  angle_deg?: number;
  view_px?: [number, number];
  outer?: Frac;
  inner?: Frac;
  borders?: Partial<Record<SideName, Border>>;
  axes?: Record<string, Axis>;
  confidence?: string;
  layout?: Layout;
  version?: string;
  print_layout?: string;
}

export interface Verdict {
  verdict: "pass" | "borderline" | "fail" | "insufficient";
  worst_pct?: number;
  uncertainty_pts?: number;
  limit?: number;
  ratio?: string;
  why?: string;
}

export interface GradeEval {
  label: string;
  verdict: Verdict["verdict"];
  verified: boolean;
  limits: { front: number; back: number };
  front: { verdict: Verdict["verdict"]; axes: Record<string, Verdict> };
  back: { verdict: Verdict["verdict"]; axes: Record<string, Verdict> };
}

export interface Check {
  name: string;
  status: "ok" | "warn" | "fail" | "missing";
  detail: string;
}

export interface CandidateSide {
  source: string | null;
  status: string | null;
  confidence: string | null;
  verdict: Verdict["verdict"] | null;
  why: string | null;
  axes: Record<string, { ratio?: string; uncertainty_pts?: number; status?: string; why?: string }>;
}

export interface Candidate {
  id: string;
  sku: string | null;
  name: string | null;
  set: string | null;
  number: string | null;
  printing: string | null;
  market: number | null;
  price_cents: number | null;
  class: "strong" | "borderline" | "unlikely" | "insufficient";
  label: string;
  reasons: string[];
  checks: Check[];
  centering: { front: CandidateSide; back: CandidateSide };
  target: { company: string; grade: string; verdict: string | null; label: string | null };
  best_pass: string | null;
  condition_source: string | null;
  condition_suggested: string | null;
  decision: { action: string; note?: string; at: number } | null;
  reservation: { card_id: string; reserved_at: number; note?: string | null; source?: string | null } | null;
  ebay_status: string;
  measured: boolean;
  axes_measured: number;
  axes_total: number;
  needs: { side: "front" | "back"; axis: string; why: string }[];
  confidence_min: string;
  box: number | null;
  row: number | null;
  position: number | null;
}

export interface CandidateList {
  total: number;
  counts: Record<string, number>;
  decision_counts: Record<string, number>;
  completeness_counts?: Record<string, number>;
  items: Candidate[];
  threshold_usd: number;
  settings: GradingSettings;
  classes: Record<string, string>;
  decisions: Record<string, string>;
}

export interface GradingSettings {
  company: string;
  target_grade: string;
  grading_fee: number | null;
  shipping_insurance: number | null;
  marketplace_fee_pct: number | null;
  marketplace_fixed_fee: number | null;
}

export interface ConditionRegions {
  source: string | null;
  sides: Record<string, {
    measurable?: boolean;
    why?: string;
    corners: Record<string, { wear?: number | null; missing?: number | null; whitening?: number | null; measurable?: boolean; why?: string }>;
    edges: Record<string, { whitening?: number | null; assessable?: boolean; nicks?: number | null; edge_visible?: boolean }>;
  }>;
  observations: { side: string; region: string; kind: string; severity: string }[];
}

export interface CenteringData {
  id: string;
  sku: string | null;
  auto: { front?: SideMeasure; back?: SideMeasure; at?: number } | null;
  manual: { front?: SideMeasure; back?: SideMeasure };
  effective: { front: SideMeasure | null; back: SideMeasure | null };
  layout: Layout;
  evaluation: { company: string; grades: Record<string, GradeEval>; best_pass: string | null };
  settings: GradingSettings;
  summary: Candidate;
  has_back: boolean;
  condition: ConditionRegions;
  references?: { front: Reference | null; back: Reference | null };
}

export interface Reference {
  split: "development" | "validation";
  reason: string;
  note?: string | null;
  source: "manual" | "automatic_confirmed";
  verified_at: number;
  axes: Record<string, Axis>;
  group?: string;
  group_source?: string;
}

export interface CompareRow {
  reference?: string;
  reference_pct?: number;
  auto_status: string;
  auto?: string;
  auto_unc?: number;
  error?: number;
  within?: boolean;
  auto_why?: string;
}

export interface CalSummary {
  reference_axes: number;
  measured: number;
  coverage: number | null;
  mean_error: number | null;
  p95_error: number | null;
  max_error: number | null;
  outside_uncertainty: number;
}

export interface CalRow {
  card_id: string;
  sku: string | null;
  name: string | null;
  side: "front" | "back";
  split: string;
  reason: string;
  source: string;
  note?: string | null;
  verified_at: number;
  auto_version?: string;
  version?: string;
  group?: string;
  group_source?: string;
  error?: string;
  compare: Record<string, CompareRow>;
}

// reasons a person gives when verifying a reference (app/services/calibration.py REASONS)
export const CAL_REASONS: Record<string, string> = {
  automatic_correct: "Automatic guides were correct",
  automatic_abstained: "Automatic measurement abstained; placed by hand",
  text_or_symbol: "Text or a symbol in the border was taken for the edge",
  artwork_edge: "An artwork edge was taken for the border edge",
  decorative_line: "A decorative or rule line was taken for the edge",
  texture: "Glitter, foil or texture moved the edge",
  outer_edge: "The outer card edge was wrong",
  dark_border: "Dark border against the scanner background",
  full_art: "Full art: frame judged by eye",
  damage: "Damage, cut or whitening at the edge",
  other: "Other (see note)",
}

export interface Finance {
  inputs: {
    raw_value: number | null;
    graded: Record<string, number | null>;
    grading_fee: number | null;
    shipping_insurance: number | null;
    marketplace_fee_pct: number | null;
    marketplace_fixed_fee: number | null;
  };
  result: {
    raw_net: number | null;
    grading_cost: number | null;
    break_even_price: number | null;
    grades: Record<string, { price: number | null; net: number | null; profit_vs_raw?: number | null; why?: string }>;
    missing: string[];
    assumptions: string;
  };
  market_reference: number | null;
  sources: Record<string, string>;
}

const enc = encodeURIComponent;
export const grading = {
  candidates: (p: { cls?: string; decision?: string; sort?: string; q?: string; completeness?: string; confidence?: string }) => {
    const qs = new URLSearchParams(Object.entries(p).filter(([, v]) => v) as [string, string][]).toString();
    return req<CandidateList>(`/grading/candidates${qs ? `?${qs}` : ""}`);
  },
  measureAll: () => req<{ queued: number; unmeasured: number; outdated: number; version: string }>(`/grading/measure-all`, { method: "POST" }),
  verify: (id: string, side: "front" | "back", reason: string, note?: string, split?: string, group?: string) =>
    req<{ reference: Reference; compare: Record<string, CompareRow>; group: { key: string; source: string; split: string } }>(
      `/cards/${enc(id)}/centering/reference/${side}`, { method: "PUT", body: JSON.stringify({ reason, note, split, group }) }),
  unverify: (id: string, side: "front" | "back") =>
    req<{ deleted: boolean }>(`/cards/${enc(id)}/centering/reference/${side}`, { method: "DELETE" }),
  references: (split?: string) =>
    req<{ rows: CalRow[]; summary: Record<string, CalSummary>; version: string;
          last_rerun: { version: string; at: number; split: string | null; summary: Record<string, CalSummary> } | null }>(
      `/calibration/references${split ? `?split=${split}` : ""}`),
  rerun: (split?: string) =>
    req<{ rows: CalRow[]; summary: Record<string, CalSummary>; version: string; at: number }>(
      `/calibration/rerun${split ? `?split=${split}` : ""}`, { method: "POST" }),
  importRefs: (doc: unknown) =>
    req<{ stored: number; unmatched: { card_id: string; side: string; why: string }[] }>(`/calibration/import`,
      { method: "POST", body: JSON.stringify(doc) }),
  settings: () => req<{ settings: GradingSettings; profiles: unknown; threshold_usd: number }>(`/grading/settings`),
  saveSettings: (b: Partial<GradingSettings>) => req(`/grading/settings`, { method: "PUT", body: JSON.stringify(b) }),
  centering: (id: string) => req<CenteringData>(`/cards/${enc(id)}/centering`),
  measure: (id: string, layout?: Layout) =>
    req<CenteringData>(`/cards/${enc(id)}/centering/measure${layout ? `?layout=${layout}` : ""}`, { method: "POST" }),
  saveManual: (id: string, side: "front" | "back", outer: Frac, inner: Frac, layout: Layout) =>
    req<CenteringData>(`/cards/${enc(id)}/centering/manual/${side}`, { method: "PUT", body: JSON.stringify({ outer, inner, layout }) }),
  resetManual: (id: string, side: "front" | "back") =>
    req<CenteringData>(`/cards/${enc(id)}/centering/manual/${side}`, { method: "DELETE" }),
  decide: (id: string, action: "sell_raw" | "review_later" | null, opts: { releaseReservation?: boolean; confirm?: boolean; note?: string } = {}) =>
    req<Candidate>(`/cards/${enc(id)}/grading/decision`, { method: "POST", body: JSON.stringify({
      action, note: opts.note, release_reservation: !!opts.releaseReservation, confirm: !!opts.confirm }) }),
  reserve: (id: string, note?: string) =>
    req<Candidate>(`/cards/${enc(id)}/grading/reserve`, { method: "POST", body: JSON.stringify({ note }) }),
  release: (id: string, note?: string) =>
    req<Candidate>(`/cards/${enc(id)}/grading/release`, { method: "POST", body: JSON.stringify({ confirm: true, note }) }),
  history: (id: string) =>
    req<{ reservation: Candidate["reservation"]; events: { event: string; at: number; note?: string | null; source?: string | null }[] }>(
      `/cards/${enc(id)}/grading/history`),
  finance: (id: string) => req<Finance>(`/cards/${enc(id)}/grading/finance`),
  saveFinance: (id: string, b: Record<string, unknown>) =>
    req<Finance>(`/cards/${enc(id)}/grading/finance`, { method: "PUT", body: JSON.stringify(b) }),
};

export const centeringImage = (id: string, side: "front" | "back", mode: string, at?: number) =>
  `/api/cards/${enc(id)}/centering/image/${side}?mode=${mode}${at ? `&v=${Math.round(at)}` : ""}`;

/** Centering from guide fractions (the same arithmetic as centering.manual_measurement). */
export function liveAxes(outer: Frac, inner: Frac, viewPx: [number, number], dpi: number, layout: Layout) {
  const ppm = dpi / 25.4;
  const w: Partial<Record<SideName, number>> = {};
  for (const s of SIDE_NAMES) {
    const o = outer[s], i = inner[s];
    if (o == null || i == null) continue;
    const size = s === "left" || s === "right" ? viewPx[0] : viewPx[1];
    const px = s === "left" || s === "top" ? (i - o) * size : (o - i) * size;
    if (px > 0) w[s] = px / ppm;
  }
  const sig = Math.SQRT2 / ppm;
  const out: Record<string, Axis & { a?: number; b?: number }> = {};
  for (const [a, b] of PAIRS[layout]) {
    const key = `${a}_${b}`;
    const wa = w[a], wb = w[b];
    if (wa == null || wb == null) {
      out[key] = { status: "abstained", why: "guide not placed" };
      continue;
    }
    const tot = wa + wb;
    const pa = (100 * wa) / tot;
    const sp = (100 * Math.sqrt((wb * sig) ** 2 + (wa * sig) ** 2)) / tot ** 2;
    out[key] = { status: "measured", ratio: `${Math.round(pa)}/${100 - Math.round(pa)}`, first_pct: pa,
      worst_pct: Math.max(pa, 100 - pa), uncertainty_pts: 2 * sp, a: wa, b: wb };
  }
  return { axes: out, widths: w };
}

export function verdictOf(ax: Axis | undefined, limit: number): Verdict["verdict"] {
  if (!ax || ax.status !== "measured" || ax.worst_pct == null) return "insufficient";
  const u = ax.uncertainty_pts ?? 0;
  if (ax.worst_pct + u <= limit) return "pass";
  if (ax.worst_pct - u > limit) return "fail";
  return "borderline";
}

export const VERDICT_LABEL: Record<string, string> = {
  pass: "pass", borderline: "borderline", fail: "fail", insufficient: "insufficient evidence",
};
export const axisLabel = (k: string) =>
  ({ left_right: "L/R", top_bottom: "T/B", left_bottom: "L/B", top_right: "T/R" } as Record<string, string>)[k] ?? k;
