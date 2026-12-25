/**
 * Headless render check for the UI states.
 *
 * The app has no browser test runner in this environment, so this renders every
 * meaningful component state with realistic Bengali data via React's server
 * renderer. It catches crashes, missing copy and broken conditional branches in
 * the whole UI surface without a DOM.
 *
 *   npm run check:render
 */
import { renderToString } from 'react-dom/server';
import { DocumentCard } from '../components/DocumentCard';
import { SettingsPanel } from '../components/SettingsPanel';
import { ProgressPanel } from '../components/ProgressPanel';
import { ResultsPanel } from '../components/ResultsPanel';
import { TextPreview } from '../components/TextPreview';
import { UploadCard } from '../components/UploadCard';
import App from '../App';
import { DEFAULT_OPTIONS } from '../types';
import type { DocumentAnalysis, JobPreview, JobRecord } from '../types';

const noop = () => {};

const document: DocumentAnalysis = {
  document_id: 'a'.repeat(32),
  file_name: 'স্ক্যান নথি.pdf',
  size_bytes: 124_000,
  page_count: 3,
  page_size: { width_pt: 595, height_pt: 842, label: 'A4' },
  detected_languages: ['ben', 'eng'],
  pages: [
    { index: 1, kind: 'digital', text_chars: 820, image_coverage: 0.01, rotation: 0, width_pt: 595, height_pt: 842, has_tables: true, legacy_fonts: [] },
    { index: 2, kind: 'scanned', text_chars: 0, image_coverage: 0.94, rotation: 0, width_pt: 595, height_pt: 842, has_tables: false, legacy_fonts: [] },
    { index: 3, kind: 'mixed', text_chars: 140, image_coverage: 0.4, rotation: 0, width_pt: 595, height_pt: 842, has_tables: false, legacy_fonts: [] },
  ],
  summary: { digital_pages: 1, scanned_pages: 1, mixed_pages: 1, empty_pages: 0 },
  warnings: ['2 page(s) need OCR — results depend on scan quality.'],
  created_at: new Date().toISOString(),
};

const job: JobRecord = {
  job_id: 'b'.repeat(32),
  document_id: document.document_id,
  status: 'completed',
  progress: 100,
  stage: 'done',
  stage_label: 'Conversion completed',
  current_page: 3,
  total_pages: 3,
  stages: [
    { key: 'analyze', label: 'Pages analysed', status: 'done', duration_ms: 220, detail: null },
    { key: 'extract', label: 'Text extraction completed', status: 'done', duration_ms: 90, detail: null },
    { key: 'ocr', label: 'OCR processing', status: 'done', duration_ms: 4200, detail: null },
    { key: 'layout', label: 'Layout reconstructed', status: 'done', duration_ms: 30, detail: null },
    { key: 'unicode', label: 'Unicode text generated', status: 'done', duration_ms: 12, detail: null },
    { key: 'docx', label: 'DOCX generated', status: 'done', duration_ms: 160, detail: null },
  ],
  options: DEFAULT_OPTIONS,
  pages: [
    { index: 1, kind: 'digital', method: 'digital', confidence: null, char_count: 820, block_count: 12, tables: 1, images: 0, engine: null, languages: [], duration_ms: 40, warnings: [] },
    { index: 2, kind: 'scanned', method: 'ocr', confidence: 62.4, char_count: 640, block_count: 9, tables: 0, images: 1, engine: 'tesseract-wasm', languages: ['ben', 'eng'], duration_ms: 3800, warnings: ['Review the preview'] },
  ],
  summary: {
    docx_size_bytes: 482_311,
    pages_processed: 3,
    digital_pages: 1,
    ocr_pages: 2,
    characters: 1842,
    bengali_characters: 1213,
    latin_characters: 629,
    avg_confidence: 62.4,
    low_confidence_pages: [2],
    elapsed_ms: 4200,
    fonts: { bengali: 'Nirmala UI', latin: 'Calibri' },
    warnings: ['Page 2: OCR confidence is low.'],
  },
  error: null,
  created_at: new Date().toISOString(),
  started_at: new Date().toISOString(),
  finished_at: new Date().toISOString(),
  expires_at: null,
};

const preview: JobPreview = {
  job_id: job.job_id,
  pages: [
    {
      index: 2,
      method: 'ocr',
      confidence: 62.4,
      text: 'স্ক্যান করা নথি\nএই নথিটি স্ক্যান করা হয়েছে।',
      truncated: false,
      low_confidence_words: [{ text: 'পরীক্ষা', confidence: 41 }],
      unicode: { bengali_ratio: 0.8, latin_ratio: 0.2, suspicious_sequences: 0, legacy_indicators: [] },
    },
  ],
};

const cases: Array<{ name: string; html: string; expects: string[] }> = [
  {
    name: 'app shell',
    html: renderToString(<App />),
    expects: ['Drop your PDF here', 'বাংলা ইউনিকোড', 'How it works', 'Built for real documents'],
  },
  {
    name: 'upload card with error',
    html: renderToString(
      <UploadCard onFile={noop} uploading={false} uploadProgress={0} health={null} error="That file is empty." onDismissError={noop} />,
    ),
    expects: ['Upload failed', 'That file is empty.'],
  },
  {
    name: 'document card',
    html: renderToString(<DocumentCard document={document} onReset={noop} />),
    expects: ['স্ক্যান নথি.pdf', '3 pages', '1 digital · 1 scanned · 1 mixed', 'Heads-up'],
  },
  {
    name: 'settings panel',
    html: renderToString(
      <SettingsPanel options={DEFAULT_OPTIONS} onChange={noop} fonts={null} pageCount={3} disabled={false} converting={false} onConvert={noop} selectedPages={3} />,
    ),
    expects: ['Conversion settings', 'Convert to Word', 'Balanced — 300 DPI', 'Preserve layout'],
  },
  {
    name: 'progress (running)',
    html: renderToString(<ProgressPanel job={{ ...job, status: 'running', progress: 46 }} onCancel={noop} onReset={noop} />),
    expects: ['Converting', '46%'],
  },
  {
    name: 'progress (failed)',
    html: renderToString(
      <ProgressPanel
        job={{ ...job, status: 'failed', error: { code: 'ocr_unavailable', message: 'No OCR engine available.', details: {} } }}
        onCancel={noop}
        onReset={noop}
      />,
    ),
    expects: ['Conversion failed', 'No OCR engine available.'],
  },
  {
    name: 'progress (reconnecting)',
    html: renderToString(
      <ProgressPanel job={{ ...job, status: 'running', progress: 12 }} reconnecting onCancel={noop} onRetry={noop} onReset={noop} />,
    ),
    expects: ['Lost contact with the server', 'reconnecting', 'Cancel'],
  },
  {
    name: 'progress (interrupted, retryable)',
    html: renderToString(
      <ProgressPanel
        job={{
          ...job,
          status: 'failed',
          error: {
            code: 'server_restarted',
            message: 'The conversion was interrupted because the server restarted.',
            details: {},
          },
        }}
        onCancel={noop}
        onRetry={noop}
        onReset={noop}
      />,
    ),
    expects: ['Conversion failed', 'interrupted', 'Try again', 'Start over'],
  },
  {
    name: 'results',
    html: renderToString(<ResultsPanel job={job} preview={preview} onOpenPreview={noop} onReset={noop} />),
    expects: ['Your Word document is ready', 'Download .docx', '62%', 'Review page 2'],
  },
  {
    name: 'text preview',
    html: renderToString(<TextPreview open preview={preview} onClose={noop} onDownload={noop} />),
    expects: ['Text preview', 'স্ক্যান করা নথি', '41%', '80% Bengali script', 'Low-confidence words'],
  },
];

// React inserts `<!-- -->` between adjacent text nodes; strip them so assertions
// can match the visible copy.
const strip = (html: string) => html.replace(/<!--.*?-->/g, '');

let failures = 0;
for (const testCase of cases) {
  const rendered = strip(testCase.html);
  const missing = testCase.expects.filter((token) => !rendered.includes(token));
  if (missing.length) {
    failures += 1;
    console.error(`✗ ${testCase.name}: missing ${missing.join(', ')}`);
  } else {
    console.log(`✓ ${testCase.name} (${rendered.length} chars)`);
  }
}

if (failures) {
  // a thrown error makes the npm script exit non-zero
  throw new Error(`${failures} UI render check(s) failed`);
}
console.log(`\nAll ${cases.length} UI states render correctly`);
