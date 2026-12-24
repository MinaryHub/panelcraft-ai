"""Minimal AutoCAD R12 DXF writer shared by the schematic and mounting-plate exporters.

Non-ASCII text (Korean names) is written as ``\\U+XXXX`` escapes with a TrueType text style, which AutoCAD and
compatible viewers render, instead of being replaced by question marks.
"""

from __future__ import annotations

LAYER_COLORS = {
    "0": 7, "TEXT": 7, "BORDER": 8, "TITLEBLOCK": 8, "WIRE": 7, "DEVICE": 5, "POWER_BUS": 1,
    "ENCLOSURE": 8, "MOUNTING_PLATE": 9, "WIRE_DUCT": 4,
    "ZONE_POWER": 5, "ZONE_DRIVE": 3, "ZONE_CONTROL": 2, "ZONE_TERMINAL": 8,
}


def dxf_text(text: str) -> str:
    """Encode text for a DXF group-1 value: single line, ASCII with \\U+XXXX escapes."""
    flat = " ".join(str(text).split())
    return "".join(ch if 32 <= ord(ch) < 127 else f"\\U+{ord(ch):04X}" if ord(ch) <= 0xFFFF else "?" for ch in flat)


class DxfDrawing:
    def __init__(self) -> None:
        self._entities: list[str] = []
        self._layers: set[str] = {"0"}

    def _layer(self, name: str) -> str:
        self._layers.add(name)
        return name

    def line(self, x1: float, y1: float, x2: float, y2: float, layer: str = "WIRE") -> None:
        self._entities += [
            "0", "LINE", "8", self._layer(layer),
            "10", f"{x1:.2f}", "20", f"{y1:.2f}", "30", "0.0",
            "11", f"{x2:.2f}", "21", f"{y2:.2f}", "31", "0.0",
        ]

    def rect(self, x: float, y: float, w: float, h: float, layer: str = "DEVICE") -> None:
        self.line(x, y, x + w, y, layer)
        self.line(x + w, y, x + w, y + h, layer)
        self.line(x + w, y + h, x, y + h, layer)
        self.line(x, y + h, x, y, layer)

    def circle(self, cx: float, cy: float, r: float, layer: str = "DEVICE") -> None:
        self._entities += [
            "0", "CIRCLE", "8", self._layer(layer),
            "10", f"{cx:.2f}", "20", f"{cy:.2f}", "30", "0.0", "40", f"{r:.2f}",
        ]

    def text(self, x: float, y: float, text: str, height: float = 3.5, layer: str = "TEXT") -> None:
        self._entities += [
            "0", "TEXT", "8", self._layer(layer),
            "10", f"{x:.2f}", "20", f"{y:.2f}", "30", "0.0",
            "40", f"{height:.2f}", "1", dxf_text(text), "7", "PANELCRAFT",
        ]

    def render(self) -> str:
        layers: list[str] = []
        for name in sorted(self._layers):
            layers += ["0", "LAYER", "2", name, "70", "0", "62", str(LAYER_COLORS.get(name, 7)), "6", "CONTINUOUS"]
        lines = [
            "0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "0", "ENDSEC",
            "0", "SECTION", "2", "TABLES",
            "0", "TABLE", "2", "LTYPE", "70", "1",
            "0", "LTYPE", "2", "CONTINUOUS", "70", "0", "3", "Solid line", "72", "65", "73", "0", "40", "0.0",
            "0", "ENDTAB",
            "0", "TABLE", "2", "LAYER", "70", str(len(self._layers)), *layers, "0", "ENDTAB",
            "0", "TABLE", "2", "STYLE", "70", "1",
            "0", "STYLE", "2", "PANELCRAFT", "70", "0", "40", "0.0", "41", "1.0", "50", "0.0", "71", "0",
            "42", "3.5", "3", "malgun.ttf", "4", "",
            "0", "ENDTAB",
            "0", "ENDSEC",
            "0", "SECTION", "2", "ENTITIES", *self._entities, "0", "ENDSEC",
            "0", "EOF",
        ]
        return "\n".join(lines) + "\n"
