"""Bake the charter's font axes for reliable Qt 6.8 desktop rendering.

Development only: pip install fonttools; python scripts/build_charte_static_fonts.py
The application loads the generated TTFs and does not need fontTools at runtime.
"""

from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont


FONT_ROOT = Path(__file__).resolve().parents[1] / "resources" / "charte-v0.5" / "fonts"
WEIGHTS = {
    400: "Regular",
    500: "Medium",
    550: "Medium550",
    600: "SemiBold",
    650: "SemiBold650",
    700: "Bold",
    750: "Bold750",
    800: "ExtraBold",
    900: "Black",
}


def build() -> None:
    for source, family, width in (
        ("archivo.ttf", "Archivo", 100.0),
        ("martian-mono.ttf", "Martian Mono", 87.5),
    ):
        for weight, style in WEIGHTS.items():
            if family == "Martian Mono" and weight > 800:
                continue
            font = TTFont(FONT_ROOT / source, recalcTimestamp=False)
            font = instantiateVariableFont(
                font, {"wght": weight, "wdth": width}, inplace=True
            )
            # Use standard typographic family/style names and RIBBI linkage.
            names = font["name"]
            for name_id in (1, 2, 3, 4, 6, 16, 17):
                names.removeNames(nameID=name_id)
            legacy_family = family if weight in (400, 700) else f"{family} {style}"
            legacy_style = "Bold" if weight == 700 else "Regular"
            values = {
                1: legacy_family,
                2: legacy_style,
                3: f"ULL-v05;{family};{style};width{width:g}",
                4: f"{family} {style}",
                6: f"{family.replace(' ', '')}-{style}",
                16: family,
                17: style,
            }
            for name_id, value in values.items():
                names.setName(value, name_id, 3, 1, 0x409)
                names.setName(value, name_id, 1, 0, 0)
            font["OS/2"].usWeightClass = weight
            # The baked width is the normal width of this desktop family.
            font["OS/2"].usWidthClass = 5
            font["OS/2"].fsSelection = (1 << 5) if weight == 700 else ((1 << 6) if weight == 400 else 0)
            font["head"].macStyle = 1 if weight == 700 else 0
            target = FONT_ROOT / f"{family.lower().replace(' ', '-')}-{weight}.ttf"
            font.save(target)
            print(target.name)


if __name__ == "__main__":
    build()
