const steps = [
  {
    title: 'Upload and inspect',
    body: 'The PDF is validated (magic bytes, size, page count) and every page is classified as digital, scanned, mixed or empty before anything is converted.',
  },
  {
    title: 'Extract or recognise',
    body: 'Digital pages keep their real text, fonts and font sizes. Raster pages are rendered at your chosen DPI, denoised, deskewed and OCR’d with Bengali + English models.',
  },
  {
    title: 'Rebuild and export',
    body: 'Layout is reconstructed into headings, paragraphs, lists, tables and images, text is normalised to Unicode, and python-docx writes a genuine editable Word file.',
  },
];

export function HowItWorks() {
  return (
    <section id="how-it-works" className="border-t border-slate-200 py-16">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="max-w-xl">
            <p className="text-xs font-semibold tracking-[0.16em] text-blue-600 uppercase">How it works</p>
            <h2 className="mt-2 text-2xl font-semibold text-slate-900 sm:text-3xl">Three honest steps</h2>
          </div>
          <p className="max-w-md text-[13px] leading-relaxed text-slate-500">
            Processing runs in the background with a live stage list, and heavy documents are handled page by page — the
            whole PDF is never loaded into memory.
          </p>
        </div>

        <ol className="mt-10 grid gap-4 md:grid-cols-3">
          {steps.map((step, index) => (
            <li key={step.title} className="relative rounded-2xl border border-slate-200 bg-white p-5">
              <span className="inline-flex size-8 items-center justify-center rounded-lg bg-blue-600 text-[13px] font-semibold text-white">
                {index + 1}
              </span>
              <h3 className="mt-4 text-[15px] font-semibold text-slate-900">{step.title}</h3>
              <p className="mt-1.5 text-[13.5px] leading-relaxed text-slate-600">{step.body}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
