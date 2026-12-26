"""Audit the exported PDF and manufacturing artwork. Requires the CAM test stack and pypdf."""
import csv
import json

import shapely as sh
from pypdf import PdfReader

from check_a4_copper import geometry, objects, root
from test_pcb import records


def main():
    if not __debug__:
        raise RuntimeError("Requires Python assertions")
    pcb = root / "pcb"
    board = list(records())
    tags = {v["value"]: v for k, _, v in board if k == "ATTR" and v["key"] == "Designator"}
    with (pcb / "A4-bom.csv").open(encoding="utf8") as f:
        refs = {row["ref"] for row in csv.DictReader(f)}
    assert len(tags) == 124 and tags.keys() == refs
    pdf = PdfReader(pcb / "A4.pdf")
    assert len(pdf.pages) == 1
    tokens = []
    # The plain string extractor can join a pin number and a designator.
    pdf.pages[0].extract_text(visitor_text=lambda s, *_: tokens.append(s.strip()))
    assert "02  G1  25 MHz TCXO / U5 CLOCK BUFFER" in tokens
    assert "J1 + J2 20981-001E-02 / MHF 7S SMT" in tokens
    assert "J1 MHF 7S 50R / 10.7 - 12.7 GHz" in tokens
    assert "J2 MHF 7S 50R / 1.85 - 2.10 GHz" in tokens
    assert not any("901-144" in s or " SMA " in s for s in tokens)
    assert all(tokens.count(ref) == 1 for ref in refs), {
        ref: tokens.count(ref) for ref in refs if tokens.count(ref) != 1}
    print("PDF, BOM and designators", len(refs))
    audit = json.loads((pcb / "A4-review/A4-drc.json").read_text("utf8"))
    for side, name in (("T", "top"), ("B", "bottom")):
        openings = objects("G" + side + "S")
        mask = sh.STRtree([geometry(obj) for obj in openings])
        bounds = sh.STRtree([sh.box(*a, *b) for a, b in (obj.bounding_box() for obj in openings)])
        ink = [geometry(obj) for obj in objects("G" + side + "O")]
        distances = sh.distance(ink, mask.geometries.take(mask.nearest(ink)))
        gap = float(min(distances))
        conservative = float(min(sh.distance(ink, bounds.geometries.take(bounds.nearest(ink)))))
        print(name, "silk to mask (mm), opening / bounding box", gap, conservative)
        assert gap >= conservative - 1e-8 and conservative >= .15
        assert abs(conservative - audit["silk_to_mask_min_mm"][name]) < .0001
        assert abs(gap - audit["silk_to_opening_contour_mm"][name]) < .0001
        if side == "T":
            tree = sh.STRtree(ink)
            # Confirm ink at each label site. Gerber strokes do not encode characters.
            for text, v in list(tags.items()) + [(v["text"], v) for k, _, v in board
                                                 if k == "STRING" and v["layerId"] == 3]:
                x, y = v["x"] * .0254, v["y"] * .0254
                # A title or multiword caption may have spaces at its midpoint.
                # Require ink on both sides, within the extents of the label.
                half = len(text) * .34 * v["fontSize"] / 40
                for sign in (-1, 1):
                    if v["angle"] == 90:
                        area = sh.box(x-.4, y+sign*.10, x+.4, y+sign*half)
                    else:
                        area = sh.box(x+sign*.10, y-.4, x+sign*half, y+.4)
                    assert tree.query(area, predicate="intersects").size, text


if __name__ == "__main__":
    main()
