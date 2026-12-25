import { documentThumbnailUrl } from '../api/client';
import { formatBytes, kindColors, kindLabels } from '../lib/format';
import type { DocumentAnalysis } from '../types';
import { Alert, Badge, Button, Card } from './ui';

export function DocumentCard({
  document,
  onReset,
  disabled,
}: {
  document: DocumentAnalysis;
  onReset: () => void;
  disabled?: boolean;
}) {
  const summary = document.summary;
  const previewPages = document.pages.slice(0, 3);

  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
        <div className="flex min-w-0 items-start gap-3">
          <span className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg bg-red-50 text-red-600">
            <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.6">
              <path d="M7 3.5h6.5L18 8v11.5A1.5 1.5 0 0 1 16.5 21h-9A1.5 1.5 0 0 1 6 19.5v-14A1.5 1.5 0 0 1 7.5 4" strokeLinejoin="round" />
              <path d="M13 4v4.5h4.5" strokeLinejoin="round" />
            </svg>
          </span>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-slate-900" title={document.file_name}>
              {document.file_name}
            </p>
            <p className="mt-0.5 text-xs text-slate-500">
              {document.page_count} page{document.page_count === 1 ? '' : 's'} · {formatBytes(document.size_bytes)} ·{' '}
              {document.page_size.label ?? 'custom size'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone="brand">
            {summary.digital_pages} digital · {summary.scanned_pages} scanned
            {summary.mixed_pages ? ` · ${summary.mixed_pages} mixed` : ''}
          </Badge>
          <Button variant="ghost" size="sm" onClick={onReset} disabled={disabled}>
            Change file
          </Button>
        </div>
      </div>

      <div className="grid gap-5 px-5 py-4 lg:grid-cols-[1fr_auto]">
        <div>
          <div className="flex flex-wrap gap-1.5">
            {document.pages.slice(0, 40).map((page) => (
              <span
                key={page.index}
                title={`Page ${page.index} · ${kindLabels[page.kind]} · ${page.text_chars} characters${page.has_tables ? ' · tables' : ''}`}
                className={`inline-flex h-7 min-w-7 items-center justify-center rounded-md border px-1.5 text-[11px] font-semibold ${kindColors[page.kind]}`}
              >
                {page.index}
              </span>
            ))}
            {document.pages.length > 40 && (
              <span className="inline-flex h-7 items-center rounded-md border border-slate-200 bg-slate-50 px-2 text-[11px] font-medium text-slate-500">
                +{document.pages.length - 40} more
              </span>
            )}
          </div>
          <p className="hint mt-2">
            Page classification comes from the real PDF content — pages with a text layer are extracted directly,
            the rest go through OCR.
          </p>

          {document.warnings.length > 0 && (
            <div className="mt-3 space-y-2">
              {document.warnings.slice(0, 3).map((warning) => (
                <Alert key={warning} tone="warn" title="Heads-up">
                  {warning}
                </Alert>
              ))}
            </div>
          )}
        </div>

        <div className="flex gap-2">
          {previewPages.map((page) => (
            <figure key={page.index} className="w-20 shrink-0">
              <img
                src={documentThumbnailUrl(document.document_id, page.index, 200)}
                alt={`Preview of page ${page.index}`}
                loading="lazy"
                className="h-28 w-20 rounded-md border border-slate-200 bg-white object-cover object-top shadow-sm"
              />
              <figcaption className="mt-1 text-center text-[10px] font-medium text-slate-500">p.{page.index}</figcaption>
            </figure>
          ))}
        </div>
      </div>
    </Card>
  );
}
