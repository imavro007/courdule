import { useRef, useState, type DragEvent } from 'react';
import { Alert, Button, Card, ProgressBar, Spinner } from './ui';
import { formatBytes } from '../lib/format';
import type { HealthResponse } from '../types';

interface UploadCardProps {
  onFile: (file: File) => void;
  uploading: boolean;
  uploadProgress: number;
  health: HealthResponse | null;
  error: string | null;
  onDismissError: () => void;
}

export function UploadCard({ onFile, uploading, uploadProgress, health, error, onDismissError }: UploadCardProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const maxMb = health?.limits.max_upload_mb ?? 50;
  const maxPages = health?.limits.max_pages ?? 200;

  const accept = (file: File | undefined) => {
    setLocalError(null);
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf') {
      setLocalError('Only PDF files are supported.');
      return;
    }
    if (file.size > maxMb * 1024 * 1024) {
      setLocalError(`That file is ${formatBytes(file.size)} — the limit is ${maxMb} MB.`);
      return;
    }
    if (file.size === 0) {
      setLocalError('That file is empty.');
      return;
    }
    onFile(file);
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    accept(event.dataTransfer.files?.[0]);
  };

  return (
    <Card className="p-4 sm:p-6">
      {error && (
        <div className="mb-4">
          <Alert tone="bad" title="Upload failed" action={<Button variant="ghost" size="sm" onClick={onDismissError}>Dismiss</Button>}>
            {error}
          </Alert>
        </div>
      )}

      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`relative flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-12 text-center transition-colors ${
          dragging ? 'border-blue-500 bg-blue-50/60' : 'border-slate-200 bg-slate-50/50 hover:border-slate-300'
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf,.pdf"
          className="sr-only"
          onChange={(event) => {
            accept(event.target.files?.[0]);
            event.target.value = '';
          }}
        />

        <span className="grid size-14 place-items-center rounded-2xl border border-slate-200 bg-white shadow-sm">
          {uploading ? (
            <Spinner className="size-6 text-blue-600" />
          ) : (
            <svg viewBox="0 0 24 24" className="size-6 text-blue-600" fill="none" stroke="currentColor" strokeWidth="1.7">
              <path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M4.5 15v3A2.5 2.5 0 0 0 7 20.5h10a2.5 2.5 0 0 0 2.5-2.5v-3" strokeLinecap="round" />
            </svg>
          )}
        </span>

        <h2 className="mt-4 text-lg font-semibold text-slate-900">
          {uploading ? 'Uploading and analysing…' : 'Drop your PDF here'}
        </h2>
        <p className="mt-1.5 max-w-md text-[13px] leading-relaxed text-slate-600">
          {uploading
            ? `Reading page structure — ${uploadProgress}% of the upload complete.`
            : `or choose a file from your device. Up to ${maxMb} MB and ${maxPages} pages; the PDF is analysed page by page as soon as it arrives.`}
        </p>

        {uploading ? (
          <div className="mt-5 w-full max-w-sm">
            <ProgressBar value={uploadProgress} />
          </div>
        ) : (
          <div className="mt-5 flex flex-wrap items-center justify-center gap-3">
            <Button onClick={() => inputRef.current?.click()} size="lg">
              Select PDF file
            </Button>
            <span className="text-xs text-slate-500">No account · files are deleted automatically</span>
          </div>
        )}

        {localError && (
          <p className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[13px] text-red-700">{localError}</p>
        )}
      </div>

      <div className="mt-4 grid gap-2 text-[12px] text-slate-500 sm:grid-cols-3">
        <span className="flex items-center gap-1.5">
          <Dot /> Text-based PDFs
        </span>
        <span className="flex items-center gap-1.5">
          <Dot /> Scanned &amp; image PDFs
        </span>
        <span className="flex items-center gap-1.5">
          <Dot /> Mixed documents
        </span>
      </div>
    </Card>
  );
}

function Dot() {
  return <span className="size-1.5 rounded-full bg-blue-500" />;
}
