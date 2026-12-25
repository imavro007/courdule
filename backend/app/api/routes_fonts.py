"""Bengali / Latin font catalogue for the DOCX exporter."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import AppState, get_state
from app.models.schemas import FontCatalog, FontOption

router = APIRouter(tags=["fonts"])

BENGALI_FONTS = [
    FontOption(name="Nirmala UI", kind="bengali", note="Ships with Windows 8+ — safest default"),
    FontOption(name="Noto Sans Bengali", kind="bengali", note="Open licence, cross-platform"),
    FontOption(name="Noto Serif Bengali", kind="bengali", note="Serif companion for Noto Sans Bengali"),
    FontOption(name="Vrinda", kind="bengali", note="Legacy Windows Bengali font"),
    FontOption(name="Shonar Bangla", kind="bengali", note="Bundled with Microsoft Office"),
    FontOption(name="Kalpurush", kind="bengali", note="Popular in Bangladesh (install separately)"),
    FontOption(name="SolaimanLipi", kind="bengali", note="Popular in Bangladesh (install separately)"),
    FontOption(name="Mukti", kind="bengali", note="Open-source Bengali font"),
]

LATIN_FONTS = [
    FontOption(name="Calibri", kind="latin", note="Default Word body font"),
    FontOption(name="Times New Roman", kind="latin", note="Serif, matches many PDFs"),
    FontOption(name="Georgia", kind="latin", note="Serif with screen-friendly metrics"),
    FontOption(name="Arial", kind="latin", note="Sans-serif, universal"),
]


@router.get("/fonts", response_model=FontCatalog)
def fonts(state: AppState = Depends(get_state)) -> FontCatalog:
    return FontCatalog(
        default=state.settings.default_bengali_font,
        latin_default=state.settings.default_latin_font,
        fonts=BENGALI_FONTS + LATIN_FONTS,
        note=(
            "A DOCX stores the font *name*, not the font file. Install the chosen Bengali font "
            "on the machine that opens the document, otherwise Word substitutes another font."
        ),
    )
