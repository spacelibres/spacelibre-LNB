"""Check the actual AMD FFVB676 package archive offline without redistributing it."""
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import zipfile

if not __debug__ or len(sys.argv)!=2:
    raise SystemExit("usage: python tests/check_ifd_package.py <AMD package ZIP> (assertions required)")

root = Path(__file__).resolve().parents[1]/"hardware/ifd/adi"
archive = Path(sys.argv[1]).read_bytes()
assert hashlib.sha256(archive).hexdigest()=="b6398572a94213a03961501ce96cbabba1266a0f5c8525c618ef6b62ba490de8"
with zipfile.ZipFile(io.BytesIO(archive)) as src:
    data = src.read("usaall/xcau15pffvb676pkg.csv")
assert hashlib.sha256(data).hexdigest()=="fea7c3e98a966605acdbe82bf21d54e453ad6e34e652ad2a228b223dbd1d31ff"
rows = csv.reader(io.StringIO(data.decode("utf-8-sig")))
header = next(row for row in rows if row and row[0]=="Pin")
assert header[:5]==["Pin","Pin Name","Memory Byte Group","Bank","I/O Type"]
pins = [row for row in rows if row and re.fullmatch(r"[A-Z]{1,2}\d+",row[0])]
official = {r[0]:r[1] for r in pins}
assert len(pins)==len(official)==676
with (root/"fpga/U6.csv").open(encoding="utf-8") as f:
    table = list(csv.DictReader(f))
assert len(table)==len(official)
assert {r["pin"]:r["function"] for r in table}==official
expected = {r["pin"]:r["net"] for r in table}
for name in ("native","board"):
    parts = json.loads((root/f"review/{name}.json").read_bytes())["components"]
    part, = [v for v in parts.values() if v["props"]["Designator"]=="U6"]
    assert part["props"]["Manufacturer Part"]=="XCAU15P-2FFVB676I"
    actual = part["pinInfoMap"]
    assert {p:v["net"] or "-" for p,v in actual.items()}==expected
    if name=="native":
        assert {p:v["name"] for p,v in actual.items()}==official
print("U6 FFVB676: 676 AMD ball names, schematic and board nets matched")
