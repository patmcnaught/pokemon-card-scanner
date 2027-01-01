// Milestone 4 API client: review, dashboard, inventory, settings.

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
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
const put = <T>(path: string, body: unknown) => req<T>(path, { method: "PUT", body: JSON.stringify(body) });
const patch = <T>(path: string, body: unknown) => req<T>(path, { method: "PATCH", body: JSON.stringify(body) });

export interface ValueRange {
  min: number | null;
  max: number | null;
  spread: number | null;
  known: boolean;
  reason: string;
}

export interface Levels {
  base_identity_known: boolean;
  exact_product_known: boolean;
  product_family_known: boolean;
  exact_printing_known: boolean;
  edition_known: boolean;
  identification_review: boolean;
  printing_only_confirmation: boolean;
  condition_review: boolean;
  eligible_for_draft: boolean;
  eligible_for_approval: boolean;
}

export interface Location {
  box: number | null;
  row: number | null;
  position: number | null;
  divider: number | null;
  provisional: boolean;
}

export type QuestionKind = "candidates" | "search" | "edition" | "finish" | "condition" | "confirm" | "image" | "done";

export interface ReviewItem {
  id: string;
  sku: string | null;
  batch_id: string | null;
  scan_seq: number | null;
  location: Location;
  status: string;
  needs: string[];
  question: QuestionKind;
  name: string | null;
  set: string | null;
  number: string | null;
  printing: string | null;
  condition: string | null;
  value: ValueRange;
  expected_net: number | null;
  priority: number;
  priority_reason: string;
  flags: string[];
  reason: string;
  confidence: number | null;
  candidate_count: number;
  levels: Levels;
  duplicates: string[];
  removed: unknown;
}

export interface Option {
  key: string;
  label: string;
  product_id?: number;
  printing?: string;
  condition?: string;
  set?: string;
  number?: string;
  language?: string;
  rarity?: string | null;
  price_min?: number | null;
  price_max?: number | null;
  printings?: string[];
  visual_distance?: number | null;
  support?: string | null;      // how the candidate was found: printed set code and number, collector number, name only
  differences?: string[];
}

export interface Question {
  kind: QuestionKind;
  prompt: string;
  options: Option[];
  note?: string;
  base_identity?: { name: string | null; number: string | null } | null;
}

export interface HistoryRow {
  id: number;
  action: string;
  payload: string;
  active_ms: number;
  created_at: number;
  undone: number;
}

export interface PrintingStatus {
  product_identified: boolean; exact_printing_identified: boolean; printing: string | null; identity_confirmed: boolean;
  open: string[]; premium_labels: string[]; value_ceiling: number | null; note: string;
  options: { kind: "printing" | "variant_product"; product_id: number; name: string; set?: string; printing: string | null;
    price?: number | null; price_min?: number | null; price_max?: number | null; tags: string[] }[];
}

export interface CardDetail extends ReviewItem {
  question_detail: Question;
  printing_status?: PrintingStatus | null;
  evidence: string[];
  base_identity: { name: string | null; number: string | null } | null;
  extracted_text: string[];
  readers: string[] | null;
  id_seconds: number | null;
  id_version: string | null;
  pricing: Record<string, unknown> | null;
  draft: { ready: boolean; problems: string[]; warnings?: string[]; title?: string } | null;
  product: {
    product_id: number;
    name: string;
    set: string;
    number: string;
    rarity: string | null;
    language: string;
    printings: Record<string, { market?: number | null }>;
  } | null;
  pair_status: string;
  pair_method: string | null;
  has_back: boolean;
  card_box?: { front: [number, number, number, number]; back: [number, number, number, number] };
  image_notes?: { front: string | null; back: string | null };
  condition_assessment?: ConditionAssessment | null;
  route?: { route: string; label?: string; reason: string; value?: number | null; expected_net?: number | null; condition_required: boolean } | null;
  regions?: { number?: [number, number, number, number]; set_code?: [number, number, number, number]; stamp?: [number, number, number, number] };
  condition_requested?: boolean;
  image_margins_mm?: { front: Record<string, number> | null; back: Record<string, number> | null };
  identity_confirmed: boolean;
  prediction_original: Record<string, unknown> | null;
  invalidations: { at: number; reason: string; cleared: string[] }[];
  history: HistoryRow[];
  photos: { n: number; kind: string }[];
  approved: boolean;
  price_cents: number | null;
  ebay_status: string;
}

export interface QueueResponse {
  queue: string;
  sort: string;
  total: number;
  items: ReviewItem[];
  counts: Record<string, number>;
  queues: Record<string, string>;
  sorts: string[];
}

export interface SessionSummary {
  cards_reviewed: number;
  actions: number;
  undone: number;
  active_minutes: number;
  median_seconds_per_card: number | null;
  p95_seconds_per_card: number | null;
  actions_per_card: number | null;
  cards_per_minute: number | null;
  corrections_per_100: number | null;
  completion_rate: number | null;
  measured: boolean;
  effort_categories?: Record<string, number>;
  human_minutes_per_1000_cards_identification?: number | null;
  inventory_cards?: number;
}

export interface ReviewSession {
  id: string;
  started_at: number;
  updated_at: number;
  ended_at: number | null;
  status: "active" | "paused" | "ended";
  queue: string;
  sort: string;
  position_card_id: string | null;
  queue_size_at_start: number;
  summary: SessionSummary;
}

export interface CatalogHit {
  product_id: number;
  name: string;
  set: string;
  number: string;
  language: string;
  rarity: string | null;
  printings: string[];
  price_max: number | null;
}

export const review = {
  queue: (queue: string, sort: string) => req<QueueResponse>(`/review/queue?queue=${queue}&sort=${sort}&limit=1000`),
  card: (id: string) => req<CardDetail>(`/review/cards/${encodeURIComponent(id)}`),
  act: (id: string, action: string, payload: Record<string, unknown>, session_id: string | null, active_ms: number) =>
    post<{ action_id: number; card: CardDetail }>(`/review/cards/${encodeURIComponent(id)}/action`, {
      action,
      payload,
      session_id,
      active_ms,
    }),
  undo: (session_id: string | null) => post<{ undone: number; card_id: string; action: string }>("/review/undo", { session_id }),
  bulk: (card_ids: string[], action: string, payload: Record<string, unknown>, session_id: string | null) =>
    post<{ group_id: string; applied: string[]; failed: { card_id: string; error: string }[] }>("/review/bulk", {
      card_ids,
      action,
      payload,
      confirm: true,
      session_id,
    }),
  startSession: (queue: string, sort: string) => post<ReviewSession>("/review/sessions", { queue, sort }),
  currentSession: () => req<ReviewSession | null>("/review/sessions/current"),
  setSession: (id: string, body: { status?: string; position?: string }) => patch<ReviewSession>(`/review/sessions/${id}`, body),
  metrics: () => req<{ overall: SessionSummary; sessions: ReviewSession[] }>("/review/metrics"),
  secondPass: (card_ids: string[], queue?: string) => post<{ queued: number; requested: number }>("/review/second-pass", { card_ids, queue }),
  search: (q: string) => req<CatalogHit[]>(`/review/catalog-search?q=${encodeURIComponent(q)}&limit=40`),
};

export async function uploadPhoto(id: string, kind: string, file: File) {
  const fd = new FormData();
  fd.append("file", file);
  const r = await fetch(`/api/cards/${encodeURIComponent(id)}/photos?kind=${kind}`, { method: "POST", body: fd });
  if (!r.ok) throw new ApiError(r.status, (await r.json().catch(() => ({ detail: r.statusText }))).detail);
  return r.json();
}
export const photoUrl = (id: string, n: number) => `/api/cards/${encodeURIComponent(id)}/photos/${n}`;

export type ImageVariant = "listing" | "condition" | "thumb" | "recognition";
// listing: whole card with background margin (default); condition: lossless whole card;
// thumb: small; raw: the immutable original scan.
export const imageUrl = (id: string, side: "front" | "back", raw = false, variant: ImageVariant = "listing") =>
  `/api/cards/${encodeURIComponent(id)}/image/${side}${raw ? "?raw=true" : variant !== "listing" ? `?variant=${variant}` : ""}`;
export const productImageUrl = (pid: number) => `/api/catalog/products/${pid}/image`;

export interface AiStatus {
  mode: string;
  recognizer_running: boolean;
  models: Record<string, { name: string; installed: boolean; loaded: { name: string; size_gb: number; vram_gb: number } | null }>;
  ollama: { ok: boolean; installed: string[]; loaded: { name: string; size_gb: number; vram_gb: number }[]; error?: string };
  stats_since_start: Record<string, number | null>;
  processing: { queue_depth: Record<string, number>; identify_pending: number; cards_per_minute_10min: number; eta_minutes: number | null };
  cloud: { enabled: boolean; spend_usd: number; note: string };
}

export interface Dashboard {
  connectivity: {
    sol: { ok: boolean };
    scanner: { probed: boolean; available: boolean | null; note?: string; error?: string };
    local_ai: { ok: boolean };
  };
  current_batch: { id: string; cards: number } | null;
  counts: Record<string, number>;
  value: {
    reference_value: number;
    reference_value_cards: number;
    estimated_realizable_net: number;
    confirmed_listing_value: number;
    held_minimum: number;
    held_minimum_cards: number;
    review_speculative: { cards: number; min_usd: number; max_usd: number; note: string };
    ebay_valuation: number | null;
    actual_sales: number | null;
    notes: Record<string, string>;
  };
  ai: AiStatus;
  review_queues: Record<string, number>;
}

export const workspace = {
  dashboard: () => req<Dashboard>("/dashboard"),
  ai: () => req<AiStatus>("/ai/status"),
  processing: () => req<{ mode: string; modes: { id: string; help: string }[]; escalation_model: string | null; recognizer_running: boolean }>("/settings/processing"),
  setMode: (mode: string) => put("/settings/processing", { mode }),
  profile: () => req<{ exclude_world_championship: boolean; active_exclusions: string[]; note: string }>("/settings/collection-profile"),
  setProfile: (body: Record<string, boolean>) => put("/settings/collection-profile", body),
  economics: () => req<Record<string, number>>("/settings/economics"),
  setEconomics: (body: Record<string, number>) => put<Record<string, number>>("/settings/economics", body),
  storage: () => req<{ layout: Record<string, number | string>; next_slot: { box: number; row: number; position: number } }>("/inventory/storage"),
  setStorage: (body: unknown) => put("/inventory/storage", body),
};

export interface InvRow {
  id: string;
  sku: string | null;
  inventory_uuid: string | null;
  batch_id: string | null;
  scan_seq: number | null;
  box: number | null;
  row: number | null;
  position: number | null;
  divider: number | null;
  provisional: boolean;
  status: string;
  name: string | null;
  set: string | null;
  number: string | null;
  printing: string | null;
  condition: string | null;
  price_cents: number | null;
  ebay_status: string;
  removed: { reason: string; at: number } | null;
  location_history: unknown[];
}

export interface LayoutCard {
  id: string;
  scan_seq: number;
  sku: string;
  box: number;
  row: number;
  position: number;
  divider: number;
  provisional: boolean;
  status: string;
  name: string | null;
  needs: string[];
  removed: unknown;
}

export const inventory = {
  search: (q: string, includeRemoved = false) =>
    req<InvRow[]>(`/inventory/search?q=${encodeURIComponent(q)}&limit=500&include_removed=${includeRemoved}`),
  batches: () => req<{ id: string; cards: number }[]>("/inventory/batches"),
  layout: (batch: string) => req<{ batch_id: string; cards: LayoutCard[] }>(`/inventory/batches/${encodeURIComponent(batch)}/layout`),
  move: (id: string, box: number, row: number, position: number) =>
    post(`/inventory/cards/${encodeURIComponent(id)}/move`, { box, row, position }),
  remove: (id: string, reason: string) => post(`/inventory/cards/${encodeURIComponent(id)}/remove`, { reason }),
  restore: (id: string) => post(`/inventory/cards/${encodeURIComponent(id)}/restore`, {}),
};

export const money = (v: number | null | undefined, dash = "n/a") => {
  if (v === null || v === undefined) return dash;
  const a = Math.abs(v);
  return (v < 0 ? "-$" : "$") + a.toFixed(a >= 100 ? 0 : 2);
};

export interface ConditionObservation {
  side: string;
  region: string;
  kind: string;
  severity: string;
  box?: [number, number, number, number];
  note?: string;
}

export interface ConditionAssessment {
  version: string;
  suggested: string | null;
  confidence: "none" | "low" | "medium";
  observations: ConditionObservation[];
  regions: { side: string; kind: string; name: string; box: [number, number, number, number]; severity: string }[];
  reasons: string[];
  limitations: string[];
  model: { name?: string; suggested?: string; notes?: string; error?: string; unsupported_grade?: string } | null;
  model_attempts?: { model: string | null; outcome: "answered" | "abstained" | "technical_failure"; reason?: string }[];
  unmeasured_corners?: string[];
  clean_measurements?: boolean;
  at?: number;
}
