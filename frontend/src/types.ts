/**
 * Shared API types — mirrors backend/app/models/schemas.py.
 * Keep both sides in sync; docs/API.md is the contract.
 */

export type PageKind = 'digital' | 'scanned' | 'mixed' | 'empty';
export type PageMethod = 'digital' | 'ocr' | 'mixed' | 'empty';
export type JobStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | 'expired';
export type StageStatus = 'pending' | 'running' | 'done' | 'skipped' | 'failed';
export type LanguageMode = 'auto' | 'ben' | 'eng' | 'ben+eng';
export type OcrQuality = 'fast' | 'balanced' | 'accurate';

export interface PageAnalysis {
  index: number;
  kind: PageKind;
  text_chars: number;
  image_coverage: number;
  rotation: number;
  width_pt: number;
  height_pt: number;
  has_tables: boolean;
  legacy_fonts: string[];
}

export interface DocumentSummaryCounts {
  digital_pages: number;
  scanned_pages: number;
  mixed_pages: number;
  empty_pages: number;
}

export interface DocumentAnalysis {
  document_id: string;
  file_name: string;
  size_bytes: number;
  page_count: number;
  page_size: { width_pt?: number; height_pt?: number; label?: string };
  detected_languages: string[];
  pages: PageAnalysis[];
  summary: DocumentSummaryCounts;
  warnings: string[];
  created_at: string;
}

export interface ConversionOptions {
  languages: LanguageMode;
  preserve_layout: boolean;
  extract_images: boolean;
  page_range: string;
  bengali_font: string;
  latin_font: string;
  ocr_quality: OcrQuality;
  deskew: boolean;
  denoise: 'auto' | 'off';
  detect_tables: boolean;
  include_headers_footers: boolean;
  ocr_psm: number;
}

export interface StageState {
  key: string;
  label: string;
  status: StageStatus;
  duration_ms: number | null;
  detail: string | null;
}

export interface PageResult {
  index: number;
  kind: PageKind;
  method: PageMethod;
  confidence: number | null;
  char_count: number;
  block_count: number;
  tables: number;
  images: number;
  engine: string | null;
  languages: string[];
  duration_ms: number;
  warnings: string[];
}

export interface JobSummary {
  docx_size_bytes: number;
  pages_processed: number;
  digital_pages: number;
  ocr_pages: number;
  characters: number;
  bengali_characters: number;
  latin_characters: number;
  avg_confidence: number | null;
  low_confidence_pages: number[];
  elapsed_ms: number;
  fonts: Record<string, string>;
  warnings: string[];
}

export interface JobError {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface JobRecord {
  job_id: string;
  document_id: string;
  status: JobStatus;
  progress: number;
  stage: string;
  stage_label: string;
  current_page: number;
  total_pages: number;
  stages: StageState[];
  options: ConversionOptions;
  pages: PageResult[];
  summary: JobSummary | null;
  error: JobError | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  expires_at: string | null;
}

export interface PreviewWord {
  text: string;
  confidence: number;
}

export interface PreviewPage {
  index: number;
  method: PageMethod;
  confidence: number | null;
  text: string;
  truncated: boolean;
  low_confidence_words: PreviewWord[];
  unicode: {
    bengali_ratio: number;
    latin_ratio: number;
    suspicious_sequences: number;
    legacy_indicators: string[];
  };
}

export interface JobPreview {
  job_id: string;
  pages: PreviewPage[];
}

export interface OcrHealth {
  engine: string | null;
  available: boolean;
  version: string | null;
  languages: { ben: boolean; eng: boolean };
  detail: string | null;
  engines_checked: Array<Record<string, unknown>>;
}

export interface HealthResponse {
  status: 'ok' | 'degraded';
  version: string;
  ocr: OcrHealth;
  limits: {
    max_upload_mb: number;
    max_pages: number;
    page_dpi: Record<string, number>;
  };
  queue: { backend: string; workers: number; depth: number };
}

export interface FontOption {
  name: string;
  kind: 'bengali' | 'latin';
  note: string;
}

export interface FontCatalog {
  default: string;
  latin_default: string;
  fonts: FontOption[];
  note: string;
}

export interface ApiErrorBody {
  error: { code: string; message: string; details: Record<string, unknown> };
}

export const DEFAULT_OPTIONS: ConversionOptions = {
  languages: 'auto',
  preserve_layout: true,
  extract_images: true,
  page_range: 'all',
  bengali_font: 'Nirmala UI',
  latin_font: 'Calibri',
  ocr_quality: 'balanced',
  deskew: true,
  denoise: 'auto',
  detect_tables: true,
  include_headers_footers: false,
  ocr_psm: 3,
};
