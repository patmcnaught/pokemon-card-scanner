// API Client

import type { Session, Card, Condition, ScannerStatus, AppConfig } from "./types";

const API_BASE = "/api";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options?.headers,
    },
  });

  if (!response.ok) {
    const error = await response.text();
    throw new Error(error || response.statusText);
  }

  return response.json();
}

// Session API
export interface SessionSummary {
  id: string;
  folder: string | null;
  total_scanned: number;
  total_identified: number;
  total_matched: number;
  total_errors: number;
}

export async function listSessions(limit: number = 50): Promise<SessionSummary[]> {
  return request(`/sessions?limit=${limit}`);
}

export async function createSession(folder: string): Promise<{ session_id: string; total: number }> {
  return request("/sessions", {
    method: "POST",
    body: JSON.stringify({ folder }),
  });
}

export async function deleteSession(sessionId: string): Promise<{ deleted: string }> {
  return request(`/sessions/${sessionId}`, { method: "DELETE" });
}

export async function getSession(sessionId: string): Promise<Session> {
  return request(`/sessions/${sessionId}`);
}

export async function processSession(sessionId: string): Promise<void> {
  return request(`/sessions/${sessionId}/process`, { method: "POST" });
}

export async function updateCard(
  sessionId: string,
  cardId: string,
  updates: {
    condition?: Condition;
    quantity?: number;
    price_cents?: number;
  }
): Promise<Card> {
  return request(`/sessions/${sessionId}/cards/${cardId}`, {
    method: "PATCH",
    body: JSON.stringify(updates),
  });
}

export async function bulkUpdate(
  sessionId: string,
  updates: {
    condition?: Condition;
    price_percent?: number;
  }
): Promise<{ updated: number }> {
  return request(`/sessions/${sessionId}/bulk`, {
    method: "POST",
    body: JSON.stringify(updates),
  });
}

export async function mergeDuplicates(sessionId: string): Promise<{ merged: number; remaining: number }> {
  return request(`/sessions/${sessionId}/merge-duplicates`, { method: "POST" });
}

export async function confirmCard(sessionId: string, cardId: string): Promise<{ confirmed: string }> {
  return request(`/sessions/${sessionId}/cards/${cardId}/confirm`, { method: "POST" });
}

export async function confirmAllCards(sessionId: string): Promise<{ confirmed_count: number }> {
  return request(`/sessions/${sessionId}/confirm-all`, { method: "POST" });
}

export async function reprocessCard(
  sessionId: string,
  cardId: string,
  rotationAngle: number
): Promise<Card> {
  return request(`/sessions/${sessionId}/cards/${cardId}/reprocess`, {
    method: "POST",
    body: JSON.stringify({ rotation_angle: rotationAngle }),
  });
}

export async function deleteCard(sessionId: string, cardId: string): Promise<{ deleted: string }> {
  return request(`/sessions/${sessionId}/cards/${cardId}`, { method: "DELETE" });
}

export function getExportUrl(sessionId: string): string {
  return `${API_BASE}/sessions/${sessionId}/export`;
}

export function getCardImageUrl(sessionId: string, cardId: string): string {
  return `${API_BASE}/sessions/${sessionId}/cards/${cardId}/image`;
}

// Scanner API
export async function getScannerStatus(): Promise<ScannerStatus> {
  return request("/scanner/status");
}

export interface BatchImage {
  filename: string;
  path: string;
}

export interface Batch {
  id: string;
  path: string;
  date: string;
  time: string;
  count: number;
  images: BatchImage[];
}

export interface BatchesResponse {
  batches: Batch[];
  total: number;
}

export async function getBatches(): Promise<BatchesResponse> {
  return request("/scanner/batches");
}

export function getBatchImageUrl(batchId: string, filename: string): string {
  return `${API_BASE}/scanner/batches/${batchId}/images/${filename}`;
}

export async function deleteBatch(batchId: string): Promise<{ deleted: number; batch_id: string }> {
  return request(`/scanner/batches/${batchId}`, { method: "DELETE" });
}

export async function deleteBatchImage(batchId: string, filename: string): Promise<{ deleted: string; batch_id: string }> {
  return request(`/scanner/batches/${batchId}/images/${filename}`, { method: "DELETE" });
}

// Config API
export async function getConfig(): Promise<AppConfig> {
  return request("/config");
}

// Catalog API
export interface CatalogSearchResult {
  product_id: number;
  set_name: string;
  product_name: string;
  number: string;
  rarity: string | null;
  market_price: number | null;
}

export async function searchCatalog(
  query: string,
  setName?: string,
  limit: number = 50
): Promise<CatalogSearchResult[]> {
  const params = new URLSearchParams({ q: query, limit: String(limit) });
  if (setName) params.set("set_name", setName);
  return request(`/catalog/search?${params}`);
}

export interface SetInfo {
  group_id: number;
  name: string;
  abbreviation: string | null;
}

export async function listSets(): Promise<SetInfo[]> {
  return request("/catalog/sets");
}

// Images API (NAS folder browsing)
export interface ImageInfo {
  filename: string;
  path: string;
  date: string;
  sequence: number;
  processed: boolean;
  session_id: string | null;
}

export interface DateGroup {
  date: string;
  count: number;
  processed_count: number;
  images: ImageInfo[];
}

export interface ImagesResponse {
  groups: DateGroup[];
  total: number;
  total_processed: number;
  total_new: number;
}

export interface DateSummary {
  date: string;
  total: number;
  processed: number;
  new: number;
}

export interface DatesResponse {
  dates: DateSummary[];
  total: number;
  total_processed: number;
  total_new: number;
}

export async function listImages(options?: {
  date?: string;
  show_processed?: boolean;
  show_new?: boolean;
}): Promise<ImagesResponse> {
  const params = new URLSearchParams();
  if (options?.date) params.set("date", options.date);
  if (options?.show_processed !== undefined) params.set("show_processed", String(options.show_processed));
  if (options?.show_new !== undefined) params.set("show_new", String(options.show_new));
  const query = params.toString();
  return request(`/images${query ? `?${query}` : ""}`);
}

export async function listDates(): Promise<DatesResponse> {
  return request("/images/dates");
}

export function getImageUrl(filename: string, options?: { raw?: boolean; rotate?: boolean }): string {
  const params = new URLSearchParams();
  if (options?.raw) params.set("raw", "true");
  if (options?.rotate !== undefined) params.set("rotate", String(options.rotate));
  const query = params.toString();
  return `${API_BASE}/images/view/${encodeURIComponent(filename)}${query ? `?${query}` : ""}`;
}

export function getThumbnailUrl(filename: string, size: number = 200): string {
  return `${API_BASE}/images/thumbnail/${encodeURIComponent(filename)}?size=${size}`;
}

export interface ImageConfig {
  nas_path: string;
  nas_accessible: boolean;
  rotate_images: boolean;
}

export async function getImageConfig(): Promise<ImageConfig> {
  return request("/images/config");
}

export async function updateImageConfig(config: { rotate?: boolean }): Promise<{ rotate_images: boolean }> {
  const params = new URLSearchParams();
  if (config.rotate !== undefined) params.set("rotate", String(config.rotate));
  return request(`/images/config?${params}`, { method: "POST" });
}

export async function deleteImage(filename: string): Promise<{ deleted: string }> {
  return request(`/images/delete/${encodeURIComponent(filename)}`, { method: "DELETE" });
}

export async function deleteMultipleImages(filenames: string[]): Promise<{ deleted: string[]; errors: Array<{ filename: string; error: string }> }> {
  return request("/images/delete-multiple", {
    method: "POST",
    body: JSON.stringify(filenames),
  });
}

// Collection API
export interface CollectionStats {
  total: number;
  matched: number;
  review: number;
  error: number;
  total_value_cents: number;
}

export interface CardListResponse {
  cards: Card[];
  total: number;
  limit: number;
  offset: number;
}

export async function getCollectionStats(): Promise<CollectionStats> {
  return request("/collection/stats");
}

export async function listCollectionCards(options?: {
  status?: string;
  limit?: number;
  offset?: number;
}): Promise<CardListResponse> {
  const params = new URLSearchParams();
  if (options?.status) params.set("status", options.status);
  if (options?.limit) params.set("limit", String(options.limit));
  if (options?.offset) params.set("offset", String(options.offset));
  const query = params.toString();
  return request(`/collection/cards${query ? `?${query}` : ""}`);
}

export async function getCollectionCard(cardId: string): Promise<Card> {
  return request(`/collection/cards/${cardId}`);
}

export async function updateCollectionCard(
  cardId: string,
  updates: {
    condition?: Condition;
    quantity?: number;
    price_cents?: number;
    product_id?: number;
  }
): Promise<Card> {
  return request(`/collection/cards/${cardId}`, {
    method: "PATCH",
    body: JSON.stringify(updates),
  });
}

export async function deleteCollectionCard(cardId: string): Promise<{ deleted: string }> {
  return request(`/collection/cards/${cardId}`, { method: "DELETE" });
}

export function getCollectionExportUrl(status?: string): string {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  const query = params.toString();
  return `${API_BASE}/collection/export${query ? `?${query}` : ""}`;
}

export function getCollectionCardImageUrl(cardId: string): string {
  return `${API_BASE}/collection/cards/${cardId}/image`;
}

// Queue API (file watcher)
export interface QueuedImage {
  id: string;
  filename: string;
  path: string;
  detected_at: string;
  batch_hint: string | null;
  status: string;
}

export interface QueueBatch {
  hint: string;
  images: QueuedImage[];
}

export interface QueueResponse {
  batches: QueueBatch[];
  total: number;
}

export async function getQueue(): Promise<QueueResponse> {
  return request("/images/queue");
}

export interface ImageWithRotation {
  path: string;
  rotation_angle: number;
}

export async function createSessionFromQueue(
  images: ImageWithRotation[]
): Promise<{ session_id: string; total: number }> {
  return request("/images/queue/create-session", {
    method: "POST",
    body: JSON.stringify({ images }),
  });
}

export async function ignoreQueuedImage(imageId: string): Promise<{ ignored: string }> {
  return request(`/images/queue/${imageId}/ignore`, { method: "POST" });
}

// SSE for queue events (new files detected)
export function subscribeToQueue(
  onEvent: (event: { type: string; data: unknown }) => void
): () => void {
  const eventSource = new EventSource(`${API_BASE}/images/queue/events`);

  eventSource.addEventListener("init", (e: MessageEvent) => {
    onEvent({ type: "init", data: JSON.parse(e.data) });
  });

  eventSource.addEventListener("new_image", (e: MessageEvent) => {
    onEvent({ type: "new_image", data: JSON.parse(e.data) });
  });

  eventSource.addEventListener("ping", () => {
    // Keepalive, ignore
  });

  eventSource.onerror = () => {
    onEvent({ type: "error", data: { error: "Connection lost" } });
  };

  return () => eventSource.close();
}

// SSE for processing events
export function subscribeToProcessing(
  sessionId: string,
  onEvent: (event: { type: string; data: unknown }) => void
): () => void {
  const eventSource = new EventSource(`${API_BASE}/sessions/${sessionId}/events`);

  eventSource.onmessage = (e) => {
    const data = JSON.parse(e.data);
    onEvent({ type: e.type || "message", data });
  };

  eventSource.addEventListener("processing", (e: MessageEvent) => {
    onEvent({ type: "processing", data: JSON.parse(e.data) });
  });

  eventSource.addEventListener("complete", (e: MessageEvent) => {
    onEvent({ type: "complete", data: JSON.parse(e.data) });
  });

  eventSource.addEventListener("done", (e: MessageEvent) => {
    onEvent({ type: "done", data: JSON.parse(e.data) });
    eventSource.close();
  });

  eventSource.onerror = () => {
    onEvent({ type: "error", data: { error: "Connection lost" } });
    eventSource.close();
  };

  return () => eventSource.close();
}

// eBay API
export interface EbayHealthCheck {
  configured: boolean;
  errors: string[];
  warnings: string[];
}

export interface EbayCardStatus {
  id: string;
  ebay_status: string;
  ebay_error: string | null;
  ebay_listing_id: string | null;
  ebay_offer_id: string | null;
}

export interface EbaySessionStatus {
  cards: EbayCardStatus[];
}

export interface EbayPublishProgress {
  stage: string;
  current: number;
  total: number;
  card_id?: string;
  message?: string;
}

export async function checkEbayHealth(): Promise<EbayHealthCheck> {
  return request("/ebay/health");
}

export interface PublishPreviewCard {
  card_id: string;
  title: string | null;
  price_cents: number | null;
  condition?: string;
  front?: string;
  back?: string | null;
  fees?: number;
  net_before_shipping_and_supplies?: number;
  problems: string[];
}

export interface PublishPreview {
  environment: "sandbox" | "production";
  production_enabled: boolean;
  cards: PublishPreviewCard[];
  publishable: number;
  blocked: number;
  total_price: number;
  estimated_fees: number;
  fee_assumptions: string;
}

export async function approveCards(
  sessionId: string,
  cardIds: string[],
  approved = true,
): Promise<{ changed: string[]; refused: Record<string, string[]> }> {
  return request(`/sessions/${sessionId}/approve`, {
    method: "POST",
    body: JSON.stringify({ card_ids: cardIds, approved }),
  });
}

export async function previewPublish(sessionId: string, cardIds: string[]): Promise<PublishPreview> {
  return request(`/ebay/sessions/${sessionId}/publish/preview`, {
    method: "POST",
    body: JSON.stringify({ card_ids: cardIds }),
  });
}

// Starts publishing exactly these cards. The events stream only reports progress.
export async function publishCards(
  sessionId: string,
  cardIds: string[],
  environment: "sandbox" | "production",
): Promise<{ status: string; cards: number; environment: string }> {
  return request(`/ebay/sessions/${sessionId}/publish`, {
    method: "POST",
    body: JSON.stringify({ card_ids: cardIds, environment, confirm: true }),
  });
}

export async function getEbayStatus(sessionId: string): Promise<EbaySessionStatus> {
  return request(`/ebay/sessions/${sessionId}/status`);
}

export async function endListing(cardId: string): Promise<{ status: string; message: string }> {
  return request(`/ebay/cards/${cardId}/end`, { method: "POST" });
}

export async function repriceListing(cardId: string, newPriceCents: number): Promise<{ status: string; message: string }> {
  return request(`/ebay/cards/${cardId}/reprice?new_price_cents=${newPriceCents}`, { method: "POST" });
}

export function subscribeToEbayPublish(
  sessionId: string,
  onEvent: (event: { type: string; data: unknown }) => void
): () => void {
  const eventSource = new EventSource(`${API_BASE}/ebay/sessions/${sessionId}/events`);

  eventSource.addEventListener("progress", (e: MessageEvent) => {
    onEvent({ type: "progress", data: JSON.parse(e.data) });
  });

  eventSource.addEventListener("complete", (e: MessageEvent) => {
    onEvent({ type: "complete", data: JSON.parse(e.data) });
    eventSource.close();
  });

  eventSource.addEventListener("error", (e: MessageEvent) => {
    onEvent({ type: "error", data: JSON.parse(e.data) });
    eventSource.close();
  });

  eventSource.addEventListener("ping", () => {
    // Keepalive, ignore
  });

  eventSource.onerror = () => {
    onEvent({ type: "error", data: { error: "Connection lost" } });
    eventSource.close();
  };

  return () => eventSource.close();
}
