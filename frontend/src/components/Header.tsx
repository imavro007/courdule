import type { HealthResponse } from '../types';

export function Header({ health }: { health: HealthResponse | null }) {
  const ocrReady = health?.ocr.available ?? false;

  return (
    <header className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/85 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
        <a href="#top" className="flex items-center gap-2.5">
          <span className="grid size-9 place-items-center rounded-xl bg-blue-600 shadow-sm">
            <svg viewBox="0 0 24 24" className="size-5 text-white" fill="none" stroke="currentColor" strokeWidth="1.7">
              <path d="M6.5 3.5h7l4.5 4.5v11a1.5 1.5 0 0 1-1.5 1.5h-10A1.5 1.5 0 0 1 5 19V5a1.5 1.5 0 0 1 1.5-1.5z" strokeLinejoin="round" />
              <path d="M13 3.8V8h4.3M8.5 12.5h7M8.5 16h4.5" strokeLinecap="round" />
            </svg>
          </span>
          <span className="leading-tight">
            <span className="block text-[15px] font-semibold tracking-tight text-slate-900">Courdule</span>
            <span className="block text-[11px] font-medium tracking-wide text-slate-500 uppercase">PDF → Unicode Word</span>
          </span>
        </a>

        <nav className="hidden items-center gap-1 text-sm font-medium text-slate-600 md:flex">
          <a className="rounded-lg px-3 py-2 transition-colors hover:bg-slate-100 hover:text-slate-900" href="#convert">
            Convert
          </a>
          <a className="rounded-lg px-3 py-2 transition-colors hover:bg-slate-100 hover:text-slate-900" href="#how-it-works">
            How it works
          </a>
          <a className="rounded-lg px-3 py-2 transition-colors hover:bg-slate-100 hover:text-slate-900" href="#features">
            Features
          </a>
          <a className="rounded-lg px-3 py-2 transition-colors hover:bg-slate-100 hover:text-slate-900" href="/api/docs" target="_blank" rel="noreferrer">
            API
          </a>
        </nav>

        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-[12px] font-medium ${
              ocrReady
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : health
                  ? 'border-amber-200 bg-amber-50 text-amber-700'
                  : 'border-slate-200 bg-slate-50 text-slate-500'
            }`}
            title={health?.ocr.detail ?? 'Checking OCR engine…'}
          >
            <span className={`size-1.5 rounded-full ${ocrReady ? 'bg-emerald-500' : health ? 'bg-amber-500' : 'bg-slate-400'}`} />
            <span className="hidden sm:inline">
              {health ? (ocrReady ? `OCR ready · ${health.ocr.engine}` : 'OCR unavailable') : 'Connecting…'}
            </span>
            <span className="sm:hidden">{health ? (ocrReady ? 'OCR' : 'No OCR') : '…'}</span>
          </span>
        </div>
      </div>
    </header>
  );
}
