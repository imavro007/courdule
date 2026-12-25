import { useState } from 'react';
import { downloadDocx } from '../api/client';
import { confidenceTone, formatBytes, formatDuration, kindLabels } from '../lib/format';
import type { JobPreview, JobRecord } from '../types';
import { Alert, Badge, Button, Card, StatTile } from './ui';

export function ResultsPanel({
  job,
  preview,
  onOpenPreview,
  onReset,
}: {
  job: JobRecord;
  preview: JobPreview | null;
  onOpenPreview: () => void;
  onReset: () => void;
}) {
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const summary = job.summary;

  const handleDownload = async () => {
    setDownloading(true);
    setDownloadError(null);
    try {
      await downloadDocx(job.job_id, 'converted-courdule.docx');
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : 'Download failed.');
    } finally {
      setDownloading(false);
    }
  };

  const ocrPages = job.pages.filter((page) => page.method === 'ocr' || page.method === 'mixed');
  const lowConfidence = summary?.low_confidence_pages ?? [];

  return (
    <div className="space-y-4" id="results">
      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 px-5 py-4">
          <div>
            <div className="flex items-center gap-2">
              <span className="grid size-6 place-items-center rounded-full bg-emerald-50 text-emerald-600">
                <svg viewBox="0 0 20 20" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="2.4">
                  <path d="M4.5 10.5l3.5 3.5 7.5-8" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
              <h2 className="text-base font-semibold text-slate-900">Your Word document is ready</h2>
            </div>
            <p className="hint mt-1">
              {summary?.pages_processed} page(s) converted in {formatDuration(summary?.elapsed_ms ?? 0)} ·{' '}
              {formatBytes(summary?.docx_size_bytes ?? 0)} · Bengali font: {summary?.fonts.bengali}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" onClick={onOpenPreview} size="md">
              Review text
            </Button>
            <Button onClick={handleDownload} loading={downloading} size="md">
              Download .docx
            </Button>
          </div>
        </div>

        <div className="grid gap-3 px-5 py-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatTile label="Pages" value={String(summary?.pages_processed ?? job.pages.length)} hint={`${summary?.digital_pages ?? 0} digital · ${summary?.ocr_pages ?? 0} OCR`} />
          <StatTile
            label="Characters"
            value={(summary?.characters ?? 0).toLocaleString()}
            hint={`${(summary?.bengali_characters ?? 0).toLocaleString()} Bengali · ${(summary?.latin_characters ?? 0).toLocaleString()} Latin`}
          />
          <StatTile
            label="OCR confidence"
            value={summary?.avg_confidence !== null && summary?.avg_confidence !== undefined ? `${summary.avg_confidence.toFixed(0)}%` : '—'}
            hint={ocrPages.length ? `${ocrPages.length} page(s) recognised by OCR` : 'Text layer only — no OCR needed'}
          />
          <StatTile
            label="Warnings"
            value={String((summary?.warnings.length ?? 0) + lowConfidence.length)}
            hint={lowConfidence.length ? `Low confidence: page ${lowConfidence.join(', ')}` : 'Nothing flagged'}
          />
        </div>

        {downloadError && (
          <div className="px-5 pb-4">
            <Alert tone="bad" title="Download failed">
              {downloadError}
            </Alert>
          </div>
        )}

        {lowConfidence.length > 0 && (
          <div className="px-5 pb-4">
            <Alert tone="warn" title={`Review page ${lowConfidence.join(', ')} before you rely on this document`}>
              OCR confidence below 70% usually means a skewed scan, faint print or very small type. The preview shows the
              exact words that were uncertain.
            </Alert>
          </div>
        )}

        <div className="overflow-x-auto border-t border-slate-200">
          <table className="w-full min-w-[640px] text-left text-[13px]">
            <thead className="bg-slate-50 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
              <tr>
                <th className="px-5 py-2.5">Page</th>
                <th className="px-3 py-2.5">Source</th>
                <th className="px-3 py-2.5">Method</th>
                <th className="px-3 py-2.5">Confidence</th>
                <th className="px-3 py-2.5">Blocks</th>
                <th className="px-3 py-2.5">Tables</th>
                <th className="px-5 py-2.5">Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {job.pages.map((page) => {
                const tone = confidenceTone(page.confidence);
                return (
                  <tr key={page.index} className="align-top">
                    <td className="px-5 py-2.5 font-medium text-slate-900">{page.index}</td>
                    <td className="px-3 py-2.5 text-slate-600">{kindLabels[page.kind]}</td>
                    <td className="px-3 py-2.5">
                      <Badge tone={page.method === 'ocr' ? 'warn' : page.method === 'mixed' ? 'brand' : 'neutral'}>
                        {page.method}
                      </Badge>
                    </td>
                    <td className="px-3 py-2.5">
                      {page.confidence === null ? (
                        <span className="text-slate-400">—</span>
                      ) : (
                        <span className="flex items-center gap-2">
                          <span className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-100">
                            <span
                              className={`block h-full rounded-full ${
                                tone === 'good' ? 'bg-emerald-500' : tone === 'warn' ? 'bg-amber-500' : 'bg-red-500'
                              }`}
                              style={{ width: `${Math.max(4, page.confidence)}%` }}
                            />
                          </span>
                          <span className="tabular-nums text-slate-600">{page.confidence.toFixed(0)}%</span>
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums text-slate-600">{page.block_count}</td>
                    <td className="px-3 py-2.5 tabular-nums text-slate-600">{page.tables}</td>
                    <td className="max-w-[260px] px-5 py-2.5 text-[12px] text-slate-500">
                      {page.warnings.length ? page.warnings[0] : <span className="text-slate-300">—</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {summary && summary.warnings.length > 0 && (
          <div className="space-y-2 border-t border-slate-200 px-5 py-4">
            {summary.warnings.slice(0, 4).map((warning) => (
              <Alert key={warning} tone="info" title="Note">
                {warning}
              </Alert>
            ))}
          </div>
        )}
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-slate-50/70 px-5 py-4">
        <p className="hint max-w-xl">
          {preview ? 'The preview shows exactly what was written into the DOCX — Unicode text you can check character by character.' : 'Generating the text preview…'}
        </p>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" onClick={onOpenPreview}>
            Open text preview
          </Button>
          <Button variant="ghost" size="sm" onClick={onReset}>
            Convert another PDF
          </Button>
        </div>
      </div>
    </div>
  );
}
