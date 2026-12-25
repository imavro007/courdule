const proofPoints = [
  'Real Unicode — Bengali vowel signs and conjuncts intact',
  'Digital, scanned and mixed PDFs in one pipeline',
  'Editable .docx with tables, headings and page breaks',
];

export function Hero() {
  return (
    <div className="mx-auto max-w-3xl px-4 pt-14 text-center sm:px-6 sm:pt-20">
      <span className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-600 shadow-sm">
        <span className="size-1.5 rounded-full bg-blue-600" />
        Bengali + English OCR · Unicode output
      </span>

      <h1 className="mt-6 text-4xl leading-[1.1] font-semibold tracking-tight text-slate-900 sm:text-[3.25rem]">
        Turn PDFs into
        <span className="relative mx-2 inline-block">
          <span className="relative z-10 text-blue-600">editable</span>
          <span className="absolute inset-x-0 bottom-1 z-0 h-3 bg-blue-100" />
        </span>
        Word documents
      </h1>

      <p className="mx-auto mt-5 max-w-2xl text-[15px] leading-relaxed text-slate-600 sm:text-base">
        Courdule reads the text layer where it exists, runs Tesseract OCR where it does not, and rebuilds
        paragraphs, headings, lists, tables and images into a genuine <span className="font-medium text-slate-900">.docx</span> —
        with proper Bengali Unicode, never Bijoy or ANSI.
      </p>

      <p className="bengali mt-4 text-[15px] text-slate-500">
        বাংলা ইউনিকোড, ভাঙা অক্ষর ছাড়াই — সম্পূর্ণ সম্পাদনাযোগ্য ওয়ার্ড ফাইল
      </p>

      <ul className="mt-8 flex flex-wrap items-center justify-center gap-x-6 gap-y-2 text-[13px] text-slate-600">
        {proofPoints.map((point) => (
          <li key={point} className="flex items-center gap-2">
            <svg viewBox="0 0 20 20" className="size-4 shrink-0 text-blue-600" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M4 10.5l4 4 8-9" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            {point}
          </li>
        ))}
      </ul>
    </div>
  );
}
