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
export async function createSession(folder: string): Promise<{ session_id: string; total: number }> {
  return request("/sessions", {
    method: "POST",
    body: JSON.stringify({ folder }),
  });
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

// Config API
export async function getConfig(): Promise<AppConfig> {
  return request("/config");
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
