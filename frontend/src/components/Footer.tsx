export function Footer({ version }: { version: string | null }) {
  return (
    <footer className="border-t border-slate-200 bg-white py-10">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 sm:px-6 md:flex-row md:items-start md:justify-between">
        <div className="max-w-sm">
          <div className="flex items-center gap-2">
            <span className="grid size-8 place-items-center rounded-lg bg-blue-600">
              <svg viewBox="0 0 24 24" className="size-4 text-white" fill="none" stroke="currentColor" strokeWidth="1.8">
                <path d="M6.5 3.5h7l4.5 4.5v11a1.5 1.5 0 0 1-1.5 1.5h-10A1.5 1.5 0 0 1 5 19V5a1.5 1.5 0 0 1 1.5-1.5z" strokeLinejoin="round" />
                <path d="M13 3.8V8h4.3" strokeLinecap="round" />
              </svg>
            </span>
            <span className="text-sm font-semibold text-slate-900">Courdule</span>
          </div>
          <p className="mt-3 text-[13px] leading-relaxed text-slate-500">
            PDF to Unicode Word conversion with Bengali and English OCR. Built with FastAPI, PyMuPDF, OpenCV,
            Tesseract and python-docx.
          </p>
          <p className="bengali mt-2 text-[13px] text-slate-400">বাংলা ইউনিকোড সমর্থিত</p>
        </div>

        <div className="grid grid-cols-2 gap-8 text-[13px] sm:grid-cols-3">
          <div>
            <p className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Product</p>
            <ul className="mt-2 space-y-1.5 text-slate-600">
              <li><a className="hover:text-slate-900" href="#convert">Convert</a></li>
              <li><a className="hover:text-slate-900" href="#how-it-works">How it works</a></li>
              <li><a className="hover:text-slate-900" href="#features">Features</a></li>
            </ul>
          </div>
          <div>
            <p className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Docs</p>
            <ul className="mt-2 space-y-1.5 text-slate-600">
              <li><a className="hover:text-slate-900" href="/api/docs" target="_blank" rel="noreferrer">API reference</a></li>
              <li><a className="hover:text-slate-900" href="/api/health" target="_blank" rel="noreferrer">Health</a></li>
              <li><a className="hover:text-slate-900" href="/api/fonts" target="_blank" rel="noreferrer">Font catalogue</a></li>
            </ul>
          </div>
          <div>
            <p className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Good to know</p>
            <ul className="mt-2 space-y-1.5 text-slate-600">
              <li>Files auto-delete</li>
              <li>No account needed</li>
              <li>Unicode only</li>
            </ul>
          </div>
        </div>
      </div>
      <div className="mx-auto mt-8 flex max-w-6xl flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 pt-6 text-[12px] text-slate-400 sm:px-6">
        <span>© {new Date().getFullYear()} Courdule. OCR accuracy depends on source quality — always review output.</span>
        <span>{version ? `v${version}` : ''}</span>
      </div>
    </footer>
  );
}
