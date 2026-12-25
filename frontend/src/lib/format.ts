import type { PageKind } from '../types';

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 KB';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDuration(ms: number | null | undefined): string {
  if (!ms || ms <= 0) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  const minutes = Math.floor(ms / 60_000);
  const seconds = Math.round((ms % 60_000) / 1000);
  return `${minutes}m ${seconds}s`;
}

export function pageRangeLabel(range: string, pageCount: number): string {
  const trimmed = range.trim();
  if (!trimmed || trimmed.toLowerCase() === 'all') return `All ${pageCount} pages`;
  return `Pages ${trimmed}`;
}

export function countSelectedPages(range: string, pageCount: number): number {
  const trimmed = range.trim().toLowerCase();
  if (!trimmed || trimmed === 'all') return pageCount;
  const pages = new Set<number>();
  for (const chunk of trimmed.split(',')) {
    const part = chunk.trim();
    if (!part) continue;
    if (part.includes('-')) {
      const [startRaw, endRaw] = part.split('-');
      const start = Number.parseInt(startRaw, 10);
      const end = Number.parseInt(endRaw, 10);
      if (Number.isNaN(start) || Number.isNaN(end)) continue;
      for (let page = Math.min(start, end); page <= Math.max(start, end); page += 1) {
        if (page >= 1 && page <= pageCount) pages.add(page);
      }
    } else {
      const page = Number.parseInt(part, 10);
      if (!Number.isNaN(page) && page >= 1 && page <= pageCount) pages.add(page);
    }
  }
  return pages.size || pageCount;
}

export function isValidPageRange(range: string): boolean {
  const trimmed = range.trim();
  if (!trimmed || trimmed.toLowerCase() === 'all') return true;
  return /^\s*\d+(\s*-\s*\d+)?(\s*,\s*\d+(\s*-\s*\d+)?)*\s*$/.test(trimmed);
}

export const kindLabels: Record<PageKind, string> = {
  digital: 'Digital',
  scanned: 'Scanned',
  mixed: 'Mixed',
  empty: 'Empty',
};

export const kindColors: Record<PageKind, string> = {
  digital: 'bg-blue-50 text-blue-700 border-blue-200',
  scanned: 'bg-amber-50 text-amber-700 border-amber-200',
  mixed: 'bg-violet-50 text-violet-700 border-violet-200',
  empty: 'bg-slate-50 text-slate-500 border-slate-200',
};

export function confidenceTone(confidence: number | null): 'good' | 'warn' | 'bad' | 'neutral' {
  if (confidence === null || Number.isNaN(confidence)) return 'neutral';
  if (confidence >= 85) return 'good';
  if (confidence >= 70) return 'warn';
  return 'bad';
}
