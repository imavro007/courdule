const features = [
  {
    title: 'Hybrid text + OCR pipeline',
    body: 'PyMuPDF reads the text layer where it exists; only pages (or image regions) without text are rasterised and sent to Tesseract. Mixed PDFs are combined page by page.',
    icon: (
      <path d="M4 7h6v10H4zM14 7h6v6h-6zM14 16h6v1h-6z" strokeLinejoin="round" />
    ),
  },
  {
    title: 'Bengali Unicode, not Bijoy',
    body: 'NFC normalisation, preserved ZWJ/ZWNJ, vowel signs and conjuncts untouched. Legacy ANSI fonts are reported as a warning instead of being silently re-encoded.',
    icon: <path d="M6 17c0-6 3-9 6-9s6 3 6 9M9 12h6M12 8v9" strokeLinecap="round" />,
  },
  {
    title: 'Layout that survives',
    body: 'Font-size based headings, paragraph regrouping, multi-column reading order, bullet/numbered lists (including Bengali ০-৯), Word tables and embedded images.',
    icon: <path d="M4 6h16M4 11h9M4 16h16M17 11h3" strokeLinecap="round" />,
  },
  {
    title: 'Confidence you can audit',
    body: 'Every OCR page reports Tesseract confidence and the preview highlights individual uncertain words — no false claim of perfect accuracy.',
    icon: <path d="M4 15l4-4 3 3 5-6 4 4" strokeLinecap="round" strokeLinejoin="round" />,
  },
  {
    title: 'Real .docx output',
    body: 'Built with python-docx: styles, complex-script Bengali font, page size and margins matched to the PDF, page breaks preserved, tables with borders.',
    icon: <path d="M7 4h7l4 4v12H7zM14 4v4h4M10 13h5M10 16h5" strokeLinejoin="round" />,
  },
  {
    title: 'Private by design',
    body: 'UUID storage keys, no path leaks, size/page limits, typed PDF sniffing and an automatic retention sweeper that deletes uploads and results.',
    icon: <path d="M12 4l7 3v5c0 4-3 7-7 8-4-1-7-4-7-8V7z" strokeLinejoin="round" />,
  },
];

export function Features() {
  return (
    <section id="features" className="border-t border-slate-200 bg-slate-50/60 py-16">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="max-w-2xl">
          <p className="text-xs font-semibold tracking-[0.16em] text-blue-600 uppercase">Built for real documents</p>
          <h2 className="mt-2 text-2xl font-semibold text-slate-900 sm:text-3xl">
            Everything the conversion actually does
          </h2>
          <p className="mt-3 text-[15px] leading-relaxed text-slate-600">
            No simulated OCR, no mock results. Each capability below maps to a module in the backend that you can read,
            test and replace.
          </p>
        </div>

        <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {features.map((feature) => (
            <article key={feature.title} className="card p-5 transition-shadow hover:shadow-[0_8px_24px_rgba(15,23,42,0.06)]">
              <span className="grid size-10 place-items-center rounded-xl border border-blue-100 bg-blue-50 text-blue-600">
                <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.6">
                  {feature.icon}
                </svg>
              </span>
              <h3 className="mt-4 text-[15px] font-semibold text-slate-900">{feature.title}</h3>
              <p className="mt-1.5 text-[13.5px] leading-relaxed text-slate-600">{feature.body}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
