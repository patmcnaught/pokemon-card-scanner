// API Types matching Python models

export type CardStatus = "pending" | "identifying" | "matched" | "review" | "error";
export type Condition = "NM" | "LP" | "MP" | "HP" | "DMG";
export type Variant = "normal" | "holo" | "reverse_holo" | "full_art" | "illustration_rare" | "special_art_rare" | "secret_rare" | "other";
export type Confidence = "high" | "medium" | "low";
export type Language = "English" | "Japanese" | "Korean" | "Chinese (S)" | "Chinese (T)" | "German" | "French" | "Italian" | "Spanish" | "Portuguese";

export interface Identification {
  name: string;
  set_name: string;
  number: string;
  variant: Variant;
  language: Language;
  hp: string | null;
  confidence: Confidence;
  source: string;
}

export interface CenteringAnalysis {
  left_right: string;
  top_bottom: string;
  left_pct: number;
  right_pct: number;
  top_pct: number;
  bottom_pct: number;
  grade_estimate: string;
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

export type EbayListingStatus = "publishing" | "not_listed" | "inventory_created" | "offer_created" | "published" | "failed";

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
  centering: CenteringAnalysis | null;
  grading_assessment: GradingAssessment | null;
  error: string | null;
  confirmed: boolean;
  ebay_sku: string | null;
  ebay_listing_id: string | null;
  ebay_offer_id: string | null;
  ebay_status: EbayListingStatus;
  ebay_error: string | null;
  ebay_image_urls: string[];
  back_filename: string | null;
  back_path: string | null;
  pair_status: "paired" | "unpaired" | "missing_back" | "uncertain";
  pair_method: string | null;
  approved: boolean;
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
  illustration_rare: "Illustration Rare",
  special_art_rare: "Special Art Rare",
  secret_rare: "Secret Rare",
  other: "Other",
};
