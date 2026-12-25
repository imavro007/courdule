import { useEffect, useMemo, useState } from 'react';
import type { JobPreview } from '../types';
import { Badge, Modal } from './ui';

export function TextPreview({
  open,
  preview,
  onClose,
  onDownload,
}: {
  open: boolean;
  preview: JobPreview | null;
  onClose: () => void;
  onDownload: () => void;
}) {
  const [activePage, setActivePage] = useState(0);
  const pages = preview?.pages ?? [];

  useEffect(() => {
    if (open) setActivePage(0);
  }, [open]);

  const page = pages[Math.min(activePage, Math.max(0, pages.length - 1))];

  const unicodeNote = useMemo(() => {
    if (!page) return null;
    const { bengali_ratio: bengali, latin_ratio: latin, suspicious_sequences: suspicious, legacy_indicators: legacy } = page.unicode;
    return { bengali, latin, suspicious, legacy };
  }, [page]);

  return (
    <Modal
      open={open}
      title="Text preview"
      subtitle="This is the Unicode text written into the .docx — check it before using the document."
      onClose={onClose}
      footer={
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="hint">
            {page?.truncated ? 'Preview truncated for display — the DOCX contains the full page.' : 'Full page shown.'}
          </p>
          <button
            type="button"
            onClick={onDownload}
            className="inline-flex h-9 items-center rounded-xl bg-blue-600 px-4 text-[13px] font-medium text-white transition-colors hover:bg-blue-700"
          >
            Download .docx
          </button>
        </div>
      }
    >
      {!preview || pages.length === 0 ? (
        <div className="px-5 py-10 text-center text-sm text-slate-500">No preview available for this job.</div>
      ) : (
        <div className="grid gap-0 lg:grid-cols-[180px_1fr]">
          <nav className="scroll-area flex gap-1 overflow-x-auto border-b border-slate-200 p-3 lg:flex-col lg:overflow-y-auto lg:border-r lg:border-b-0">
            {pages.map((item, index) => (
              <button
                key={item.index}
                type="button"
                onClick={() => setActivePage(index)}
                className={`flex shrink-0 items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-[13px] transition-colors ${
                  index === activePage ? 'bg-blue-50 font-medium text-blue-700' : 'text-slate-600 hover:bg-slate-50'
                }`}
              >
                <span>Page {item.index}</span>
                <span className="text-[11px] text-slate-400">
                  {item.confidence === null ? item.method : `${item.confidence.toFixed(0)}%`}
                </span>
              </button>
            ))}
          </nav>

          <div className="min-w-0 p-4 sm:p-5">
            {page && (
              <>
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <Badge tone={page.method === 'ocr' ? 'warn' : page.method === 'mixed' ? 'brand' : 'neutral'}>
                    {page.method === 'ocr' ? 'OCR text' : page.method === 'mixed' ? 'text layer + OCR' : 'text layer'}
                  </Badge>
                  {page.confidence !== null && <Badge tone="neutral">confidence {page.confidence.toFixed(0)}%</Badge>}
                  {unicodeNote && unicodeNote.bengali > 0.05 && (
                    <Badge tone="good">{(unicodeNote.bengali * 100).toFixed(0)}% Bengali script</Badge>
                  )}
                  {unicodeNote && unicodeNote.suspicious > 0 && (
                    <Badge tone="warn">{unicodeNote.suspicious} suspicious marks</Badge>
                  )}
                  {unicodeNote && unicodeNote.legacy.length > 0 && <Badge tone="bad">legacy ANSI suspected</Badge>}
                </div>

                <pre className="bengali scroll-area max-h-[46vh] overflow-auto rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-[14.5px] leading-[1.9] whitespace-pre-wrap text-slate-800">
                  {page.text || 'No text was extracted from this page.'}
                </pre>

                {page.low_confidence_words.length > 0 && (
                  <div className="mt-4">
                    <p className="text-[12px] font-semibold tracking-wide text-slate-500 uppercase">
                      Low-confidence words — verify these
                    </p>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {page.low_confidence_words.map((word, index) => (
                        <span
                          key={`${word.text}-${index}`}
                          className="bengali inline-flex items-center gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[13px] text-amber-900"
                          title={`OCR confidence ${word.confidence}%`}
                        >
                          {word.text}
                          <span className="text-[10px] font-semibold text-amber-600">{word.confidence.toFixed(0)}%</span>
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
