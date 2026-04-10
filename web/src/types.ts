// API Types matching Python models

export type CardStatus = "pending" | "identifying" | "matched" | "review" | "error";
export type Condition = "NM" | "LP" | "MP" | "HP" | "DMG";
export type Variant = "normal" | "holo" | "reverse_holo" | "full_art" | "secret_rare" | "other";
export type Confidence = "high" | "medium" | "low";

export interface Identification {
  name: string;
  set_name: string;
  number: string;
  variant: Variant;
  hp: string | null;
  confidence: Confidence;
  source: string;
}

export interface GradingAssessment {
  centering_score: string | null;
  corners: string | null;
  edges: string | null;
  surface: string | null;
  likelihood: string;
  notes: string | null;
}

export interface CatalogEntry {
  product_id: number;
  set_name: string;
  product_name: string;
  number: string;
  rarity: string | null;
  market_price: number | null;
}

export interface Card {
  id: string;
  filename: string;
  path: string;
  status: CardStatus;
  identification: Identification | null;
  catalog_entry: CatalogEntry | null;
  condition: Condition;
  quantity: number;
  price_cents: number | null;
  grading_assessment: GradingAssessment | null;
  error: string | null;
}

export interface BulkSettings {
  condition: Condition;
  price_percent: number;
  grading_enabled: boolean;
  grading_value_threshold: number;
}

export interface Session {
  id: string;
  folder: string | null;
  cards: Card[];
  bulk_settings: BulkSettings;
  total_scanned: number;
  total_identified: number;
  total_matched: number;
  total_errors: number;
}

export interface ScannerStatus {
  available: boolean;
  device: string | null;
  ready: boolean;
  error: string | null;
}

export interface AppConfig {
  grading_threshold: number;
  default_condition: Condition;
  price_percent: number;
  claude_enabled: boolean;
}

// Condition display names
export const CONDITION_LABELS: Record<Condition, string> = {
  NM: "Near Mint",
  LP: "Lightly Played",
  MP: "Moderately Played",
  HP: "Heavily Played",
  DMG: "Damaged",
};

// Variant display names
export const VARIANT_LABELS: Record<Variant, string> = {
  normal: "Normal",
  holo: "Holo",
  reverse_holo: "Reverse Holo",
  full_art: "Full Art",
  secret_rare: "Secret Rare",
  other: "Other",
};
