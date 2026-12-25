import { isValidPageRange } from '../lib/format';
import type { ConversionOptions, FontCatalog } from '../types';
import { Button, Card, Select, ToggleRow } from './ui';

interface SettingsPanelProps {
  options: ConversionOptions;
  onChange: (patch: Partial<ConversionOptions>) => void;
  fonts: FontCatalog | null;
  pageCount: number;
  disabled: boolean;
  converting: boolean;
  onConvert: () => void;
  selectedPages: number;
}

export function SettingsPanel({
  options,
  onChange,
  fonts,
  pageCount,
  disabled,
  converting,
  onConvert,
  selectedPages,
}: SettingsPanelProps) {
  const rangeValid = isValidPageRange(options.page_range);
  const bengaliFonts = fonts?.fonts.filter((font) => font.kind === 'bengali') ?? [];
  const canConvert = !disabled && !converting && rangeValid;

  return (
    <Card className="overflow-hidden">
      <div className="border-b border-slate-200 px-5 py-4">
        <h2 className="text-sm font-semibold text-slate-900">Conversion settings</h2>
        <p className="hint mt-0.5">Output format: Word document (.docx) — fully editable, real Unicode text.</p>
      </div>

      <div className="grid gap-5 px-5 py-5 sm:grid-cols-2">
        <label className="block">
          <span className="label mb-1.5 block">Pages</span>
          <input
            className={`field ${rangeValid ? '' : 'border-red-300 focus:border-red-500 focus:ring-red-500/10'}`}
            value={options.page_range}
            placeholder={`all, or 1-8,12`}
            onChange={(event) => onChange({ page_range: event.target.value })}
            disabled={disabled}
            inputMode="numeric"
            aria-invalid={!rangeValid}
          />
          <span className="hint mt-1 block">
            {rangeValid
              ? `${selectedPages} of ${pageCount} pages selected`
              : 'Use "all", a page ("3") or ranges ("1-5,8")'}
          </span>
        </label>

        <Select
          label="OCR language"
          value={options.languages}
          onChange={(value) => onChange({ languages: value as ConversionOptions['languages'] })}
          disabled={disabled}
          hint="Auto uses the languages found in the PDF text layer, defaulting to Bengali + English."
        >
          <option value="auto">Auto detect</option>
          <option value="ben+eng">Bengali + English</option>
          <option value="ben">Bengali only</option>
          <option value="eng">English only</option>
        </Select>

        <Select
          label="OCR quality"
          value={options.ocr_quality}
          onChange={(value) => onChange({ ocr_quality: value as ConversionOptions['ocr_quality'] })}
          disabled={disabled}
          hint="Higher DPI improves small Bengali type but takes longer per page."
        >
          <option value="fast">Fast — 200 DPI</option>
          <option value="balanced">Balanced — 300 DPI</option>
          <option value="accurate">Accurate — 400 DPI + adaptive threshold</option>
        </Select>

        <Select
          label="Bengali font in the DOCX"
          value={options.bengali_font}
          onChange={(value) => onChange({ bengali_font: value })}
          disabled={disabled}
          hint="Stored as a font name; install it on the machine that opens the file."
        >
          {(bengaliFonts.length ? bengaliFonts : [{ name: options.bengali_font, note: '', kind: 'bengali' as const }]).map(
            (font) => (
              <option key={font.name} value={font.name}>
                {font.name}
              </option>
            ),
          )}
        </Select>

        <div className="sm:col-span-2 grid gap-3 rounded-xl border border-slate-200 bg-slate-50/60 p-4 sm:grid-cols-2">
          <ToggleRow
            label="Preserve layout"
            hint="Columns, alignment, headings and reading order"
            checked={options.preserve_layout}
            onChange={(value) => onChange({ preserve_layout: value })}
            disabled={disabled}
          />
          <ToggleRow
            label="Extract images"
            hint="Embed pictures from the PDF"
            checked={options.extract_images}
            onChange={(value) => onChange({ extract_images: value })}
            disabled={disabled}
          />
          <ToggleRow
            label="Detect tables"
            hint="Rebuild grids as real Word tables"
            checked={options.detect_tables}
            onChange={(value) => onChange({ detect_tables: value })}
            disabled={disabled}
          />
          <ToggleRow
            label="Deskew scanned pages"
            hint="Correct rotated scans before OCR"
            checked={options.deskew}
            onChange={(value) => onChange({ deskew: value })}
            disabled={disabled}
          />
          <ToggleRow
            label="Denoise"
            hint="Remove scanner grain from noisy pages"
            checked={options.denoise === 'auto'}
            onChange={(value) => onChange({ denoise: value ? 'auto' : 'off' })}
            disabled={disabled}
          />
          <ToggleRow
            label="Keep headers & footers"
            hint="Copy repeating top/bottom lines into the Word header"
            checked={options.include_headers_footers}
            onChange={(value) => onChange({ include_headers_footers: value })}
            disabled={disabled}
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/60 px-5 py-4">
        <p className="hint max-w-sm">
          OCR accuracy depends on scan quality. Every OCR page reports a confidence score and a text preview so you can
          check the result before using it.
        </p>
        <Button size="lg" onClick={onConvert} disabled={!canConvert} loading={converting}>
          {converting ? 'Starting…' : 'Convert to Word'}
        </Button>
      </div>
    </Card>
  );
}
