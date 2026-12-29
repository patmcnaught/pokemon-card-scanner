// Milestone 5 API client: unattended operation (batches, quarantine, drafts, notifications, metrics, scanner).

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
const post = <T>(path: string, body: unknown) => req<T>(path, { method: "POST", body: JSON.stringify(body) });
const enc = encodeURIComponent;

export interface Blocker {
  stage: string;
  reason: string;
  action?: string;
}

export interface BatchCounts {
  sheets: number;
  paired: number;
  quarantined: number;
  missing: number;
  identified: number;
  review: number;
  processing: number;
  failed: number;
  draft_ready: number;
  approved: number;
  bulk: number;
  removed: number;
  blocked: number;
}

export interface BatchProgress {
  session_id: string;
  created_at: string | null;
  state: "processing" | "needs attention" | "awaiting review" | "complete";
  counts: BatchCounts;
  last_activity: number | null;
  notified: boolean;
}

export interface BatchCard {
  id: string;
  sku: string | null;
  scan_seq: number | null;
  status: string;
  pair_status: string;
  name: string | null;
  set: string | null;
  number: string | null;
  draft_ready: boolean;
  approved: boolean;
  bulk: boolean;
  price_cents: number | null;
  blockers: Blocker[];
}

export interface QuarantineSheet {
  card_id: string;
  session_id: string;
  sku: string | null;
  scan_seq: number | null;
  reason: string | null;
  files: { n: number; name: string; url: string }[];
}

export interface Draft {
  title?: string;
  description_html?: string;
  price?: number;
  aspects?: Record<string, string[]>;
  condition?: string | null;
  images_local?: string[];
  problems: string[];
  warnings?: string[];
  ready: boolean;
}

export interface DraftRow {
  id: string;
  sku: string | null;
  batch_id: string | null;
  scan_seq: number | null;
  state: "ready" | "blocked" | "approved" | "bulk";
  name: string | null;
  set: string | null;
  number: string | null;
  condition: string | null;
  price_cents: number | null;
  expected_net: number | null;
  recommendation: string | null;
  draft: Draft | null;
  blockers: Blocker[];
}

export interface Notice {
  id: number;
  kind: string;
  severity: "info" | "warning" | "error";
  title: string;
  body: string | null;
  count: number;
  created_at: number;
  updated_at: number;
  read_at: number | null;
  data: Record<string, unknown>;
}

export interface OpsMetrics {
  cards: number;
  human_minutes_per_100_cards: { measured: number | null; measured_on_cards: number; estimated_remaining: number | null; estimate_basis: string };
  identification_intervention_pct: number | null;
  finish_intervention_pct: number | null;
  condition_intervention_pct: number | null;
  manual_actions_per_batch: Record<string, number>;
  incorrect_automatic_acceptances: number;
  cards_recovered_after_interruptions: number;
  failed_jobs: number;
  draft_ready_pct: number | null;
  bulk_recommended_pct: number | null;
}

export interface Valuation {
  cards: number;
  reference_value_usd: number;
  reference_value_cards: number;
  estimated_realizable_net_usd: number;
  individual_listing: { cards: number; reference_value: number; expected_net: number };
  bulk: { cards: number; reference_value: number; realizable: number };
  lot: { cards: number; reference_value: number; realizable: number };
  held: { cards: number; by_reason: Record<string, number> };
  confirmed_listing_value_usd: number;
  held_minimum_usd: number;
  held_minimum_cards: number;
  unpriced_cards: number;
  review_speculative: { cards: number; min_usd: number; max_usd: number; note: string };
  by_batch: { batch: string | null; cards: number; reference_value: number; realizable_net: number; held: number }[];
  condition: { provisional_suggestions: Record<string, number>; assessed: number; model_technical_failures: number;
    model_abstentions: number; person_confirmed: number; validated_against_known_condition: number; note: string };
  cards_requiring_attention: number;
  processing_complete_pct: number | null;
  estimated_remaining_human_minutes: number;
  estimate_basis: string;
  by_set: { set: string; cards: number; reference_value: number }[];
  value_bands: Record<string, number>;
  ebay_valuation_usd: number | null;
  realized_proceeds_usd: number | null;
  notes: Record<string, string>;
}

export const ops = {
  batches: () => req<BatchProgress[]>("/batches/progress"),
  batchCards: (id: string) => req<BatchCard[]>(`/batches/${enc(id)}/cards`),
  blockers: (id: string) => req<Blocker[]>(`/cards/${enc(id)}/blockers`),
  quarantine: (session?: string) => req<QuarantineSheet[]>(`/quarantine${session ? `?session_id=${enc(session)}` : ""}`),
  resolve: (cardId: string, action: "pair" | "front_only" | "not_a_card", front?: string, back?: string) =>
    post<{ card_id: string }>(`/quarantine/${enc(cardId)}/resolve`, { action, front, back }),
  swap: (cardId: string) => post<{ swapped: boolean }>(`/cards/${enc(cardId)}/pairing`, { action: "swap" }),
  reprocess: (ids: string[], how: "second_pass" | "full") =>
    post<{ queued: string[]; skipped: Record<string, string> }>("/cards/reprocess", { card_ids: ids, how }),
  drafts: (state = "all") => req<DraftRow[]>(`/drafts?state=${enc(state)}`),
  approve: (ids: string[], approved: boolean, confirm = false) =>
    post<{ changed: string[]; refused: Record<string, string[]> }>("/drafts/approve", { card_ids: ids, approved, confirm }),
  notifications: () => req<{ unread: number; items: Notice[] }>("/notifications"),
  markRead: (ids?: number[]) => post<{ marked: number }>("/notifications/read", { ids: ids ?? null }),
  metrics: () => req<OpsMetrics>("/metrics/operations"),
  valuation: () => req<Valuation>("/inventory/valuation"),
  routing: () => req<Record<string, number | Record<string, string> | string>>("/settings/routing"),
  setRouting: (body: Record<string, number>) => req("/settings/routing", { method: "PUT", body: JSON.stringify(body) }),
  applyRouting: () => post<{ queued: number }>("/settings/routing/apply", {}),
  assessCondition: (id: string) => post<{ queued: boolean }>(`/cards/${enc(id)}/condition/assess`, {}),
  scannerStatus: () => req<{ available: boolean; device: string | null; ready: boolean; error: string | null }>("/scanner/status"),
  startScan: (expected_sheets: number | null) => post<{ batch_id?: string }>("/scanner/scan", { dpi: 600, duplex: true, expected_sheets }),
  cancelScan: () => post("/scanner/scan/cancel", {}),
  transferNow: () => post("/transfer/now", {}),
};

export const STATE_CLASS: Record<string, string> = {
  processing: "st-proc",
  "needs attention": "st-warn",
  "awaiting review": "st-info",
  complete: "st-ok",
};
