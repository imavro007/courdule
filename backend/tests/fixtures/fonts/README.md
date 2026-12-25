# Test fonts

`NotoSansBengali-Regular.ttf` is used **only** to build PDF fixtures in tests.

* Family: Noto Sans Bengali (Regular)
* Licence: SIL Open Font License 1.1
* Provenance: extracted from the npm package `@fontsource/noto-sans-bengali@5.3.1`
  (`files/noto-sans-bengali-bengali-400-normal.woff2`), converted WOFF2 → TTF with
  `fonttools` so PyMuPDF/Pillow can embed it.

The application itself never depends on this file: it only writes font *names* into
the DOCX and lets Word do the rendering.
