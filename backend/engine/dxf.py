"""Minimal AutoCAD R12 (AC1009) DXF writer."""

from __future__ import annotations


def _encode_text(text: str) -> str:
    """R12 is an ASCII format; other characters use AutoCAD's \\U+XXXX notation."""
    line = " ".join(text.split())
    return "".join(ch if 32 <= ord(ch) < 127 else f"\\U+{ord(ch):04X}" for ch in line if ord(ch) <= 0xFFFF)


class DxfDrawing:
    def __init__(self) -> None:
        self._entities: list[str] = []
        self._layers: dict[str, None] = {}

    def _add(self, kind: str, layer: str, *pairs: str) -> None:
        self._layers[layer] = None
        self._entities += ["0", kind, "8", layer, *pairs]

    def line(self, x1: float, y1: float, x2: float, y2: float, layer: str = "WIRE") -> None:
        self._add(
            "LINE", layer, "10", f"{x1:.2f}", "20", f"{y1:.2f}", "30", "0.0", "11", f"{x2:.2f}", "21", f"{y2:.2f}", "31", "0.0"
        )

    def rect(self, x: float, y: float, w: float, h: float, layer: str = "DEVICE") -> None:
        corners = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]):
            self.line(x1, y1, x2, y2, layer)

    def circle(self, cx: float, cy: float, r: float, layer: str = "DEVICE") -> None:
        self._add("CIRCLE", layer, "10", f"{cx:.2f}", "20", f"{cy:.2f}", "30", "0.0", "40", f"{r:.2f}")

    def text(self, x: float, y: float, content: str, height: float = 3.5, layer: str = "TEXT") -> None:
        self._add("TEXT", layer, "10", f"{x:.2f}", "20", f"{y:.2f}", "30", "0.0", "40", f"{height:.2f}", "1", _encode_text(content))

    def render(self) -> str:
        table = ["0", "TABLE", "2", "LAYER", "70", str(len(self._layers))]
        for index, layer in enumerate(self._layers):
            table += ["0", "LAYER", "2", layer, "70", "0", "62", str(index % 7 + 1), "6", "CONTINUOUS"]
        lines = [
            "0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "0", "ENDSEC",
            "0", "SECTION", "2", "TABLES",
            "0", "TABLE", "2", "LTYPE", "70", "1",
            "0", "LTYPE", "2", "CONTINUOUS", "70", "0", "3", "Solid line", "72", "65", "73", "0", "40", "0.0",
            "0", "ENDTAB", *table, "0", "ENDTAB", "0", "ENDSEC",
            "0", "SECTION", "2", "ENTITIES", *self._entities, "0", "ENDSEC", "0", "EOF",
        ]
        return "\n".join(lines) + "\n"
