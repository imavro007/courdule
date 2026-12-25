import { useCallback, useEffect, useMemo, useState } from 'react';
import { getFonts, getHealth } from './api/client';
import { useConversion } from './hooks/useConversion';
import { countSelectedPages, isValidPageRange } from './lib/format';
import { DEFAULT_OPTIONS, type ConversionOptions, type FontCatalog, type HealthResponse } from './types';
import { Header } from './components/Header';
import { Hero } from './components/Hero';
import { UploadCard } from './components/UploadCard';
import { DocumentCard } from './components/DocumentCard';
import { SettingsPanel } from './components/SettingsPanel';
import { ProgressPanel } from './components/ProgressPanel';
import { ResultsPanel } from './components/ResultsPanel';
import { TextPreview } from './components/TextPreview';
import { Features } from './components/Features';
import { HowItWorks } from './components/HowItWorks';
import { Footer } from './components/Footer';
import { Alert, Button, Card, ProgressBar, Spinner } from './components/ui';
import { downloadDocx } from './api/client';

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [fonts, setFonts] = useState<FontCatalog | null>(null);
  const [options, setOptions] = useState<ConversionOptions>(DEFAULT_OPTIONS);
  const [previewOpen, setPreviewOpen] = useState(false);
  const conversion = useConversion();

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const [healthResponse, fontResponse] = await Promise.all([getHealth(), getFonts()]);
        if (cancelled) return;
        setHealth(healthResponse);
        setFonts(fontResponse);
        setOptions((current) => ({
          ...current,
          bengali_font: current.bengali_font || fontResponse.default,
          latin_font: current.latin_font || fontResponse.latin_default,
        }));
      } catch {
        if (!cancelled) setHealth(null);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  const patchOptions = useCallback((patch: Partial<ConversionOptions>) => {
    setOptions((current) => ({ ...current, ...patch }));
  }, []);

  const doc = conversion.document;
  const job = conversion.job;
  const jobActive = job?.status === 'queued' || job?.status === 'running';
  const jobDone = job?.status === 'completed';
  const selectedPages = useMemo(
    () => (doc ? countSelectedPages(options.page_range, doc.page_count) : 0),
    [doc, options.page_range],
  );

  const startConversion = useCallback(() => {
    if (!doc) return;
    if (!isValidPageRange(options.page_range)) return;
    setPreviewOpen(false);
    void conversion.start(options);
  }, [conversion, doc, options]);

  const handleDownload = useCallback(async () => {
    if (!job) return;
    try {
      await downloadDocx(job.job_id, 'converted-courdule.docx');
    } catch {
      /* the results panel surfaces download errors itself */
    }
  }, [job]);

  const ocrMissing = health !== null && !health.ocr.available;

  return (
    <div id="top" className="min-h-screen bg-white">
      <Header health={health} />
      <Hero />

      <main id="convert" className="mx-auto max-w-6xl px-4 pt-10 pb-16 sm:px-6">
        <div className="mx-auto max-w-4xl">
          {ocrMissing && (
            <div className="mb-4">
              <Alert tone="warn" title="OCR engine is not available on this server">
                Digital PDFs still convert normally. To convert scanned pages, install Tesseract with the Bengali and
                English language data, or run <code className="rounded bg-white/60 px-1">npm ci</code> in{' '}
                <code className="rounded bg-white/60 px-1">backend/ocr_worker</code>. Details:{' '}
                {health?.ocr.detail ?? 'unknown'}.
              </Alert>
            </div>
          )}

          {conversion.error && !job?.error && (
            <div className="mb-4">
              <Alert
                tone="bad"
                title="Something went wrong"
                action={
                  <Button variant="ghost" size="sm" onClick={conversion.clearError}>
                    Dismiss
                  </Button>
                }
              >
                {conversion.error.message}
              </Alert>
            </div>
          )}

          {!doc ? (
            <UploadCard
              onFile={(file) => void conversion.upload(file)}
              uploading={conversion.uploading}
              uploadProgress={conversion.uploadProgress}
              health={health}
              error={conversion.error?.code === 'upload_failed' || conversion.error?.code === 'invalid_pdf' ? conversion.error.message : null}
              onDismissError={conversion.clearError}
            />
          ) : (
            <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
              <div className="space-y-5">
                <DocumentCard document={doc} onReset={() => void conversion.reset()} disabled={jobActive} />
                <SettingsPanel
                  options={options}
                  onChange={patchOptions}
                  fonts={fonts}
                  pageCount={doc.page_count}
                  disabled={jobActive || jobDone || conversion.starting}
                  converting={conversion.starting}
                  onConvert={startConversion}
                  selectedPages={selectedPages}
                />
              </div>

              <aside className="space-y-4 lg:sticky lg:top-20">
                {job ? (
                  <ProgressPanel
                    job={job}
                    reconnecting={conversion.reconnecting}
                    onCancel={() => void conversion.cancel()}
                    onRetry={() => void conversion.retry()}
                    onReset={() => void conversion.reset()}
                  />
                ) : (
                  <Card className="p-5">
                    <h2 className="text-sm font-semibold text-slate-900">Ready to convert</h2>
                    <p className="hint mt-1">
                      {selectedPages} page(s) will be processed with the settings on the left. Digital text is extracted
                      directly; scanned pages go through OCR.
                    </p>
                    <div className="mt-4 space-y-2 text-[13px] text-slate-600">
                      <Row label="OCR language" value={languageLabel(options.languages)} />
                      <Row label="Quality" value={`${options.ocr_quality} · ${options.ocr_quality === 'fast' ? 200 : options.ocr_quality === 'balanced' ? 300 : 400} DPI`} />
                      <Row label="Layout" value={options.preserve_layout ? 'Preserved' : 'Flattened'} />
                      <Row label="Bengali font" value={options.bengali_font} />
                    </div>
                    <div className="mt-4">
                      <ProgressBar value={0} />
                      <p className="hint mt-2">Live progress appears here once the job starts.</p>
                    </div>
                  </Card>
                )}

                {jobActive && (
                  <Card className="p-4">
                    <div className="flex items-center gap-2 text-[13px] text-slate-600">
                      <Spinner className="size-4 text-blue-600" />
                      Keep this tab open — the job continues on the server.
                    </div>
                  </Card>
                )}
              </aside>
            </div>
          )}

          {jobDone && (
            <div className="mt-6">
              <ResultsPanel
                job={job}
                preview={conversion.preview}
                onOpenPreview={() => setPreviewOpen(true)}
                onReset={() => void conversion.reset()}
              />
            </div>
          )}
        </div>
      </main>

      <HowItWorks />
      <Features />
      <Footer version={health?.version ?? null} />

      <TextPreview
        open={previewOpen}
        preview={conversion.preview}
        onClose={() => setPreviewOpen(false)}
        onDownload={() => void handleDownload()}
      />
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="text-slate-500">{label}</span>
      <span className="truncate font-medium text-slate-800">{value}</span>
    </div>
  );
}

function languageLabel(language: ConversionOptions['languages']): string {
  switch (language) {
    case 'ben':
      return 'Bengali';
    case 'eng':
      return 'English';
    case 'ben+eng':
      return 'Bengali + English';
    default:
      return 'Auto detect';
  }
}
