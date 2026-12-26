"""V1 engineering freeze, independent of the software patch counter."""
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
import re
import subprocess
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
HW = ROOT / "hardware/lnb-v1"
PCB = HW / "pcb"
REVIEW = PCB / "V1-review"
LOCK = HW / "V1.lock.json"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


class Baseline(unittest.TestCase):
    def test_freeze(self):
        lock = json.loads(LOCK.read_bytes())
        self.assertEqual((lock["revision"],lock["state"]), ("V1","FROZEN"))
        self.assertEqual(lock["software_at_freeze"], "0.0.21")
        if git("tag","-l","V1").strip():
            self.assertEqual(git("show","refs/tags/V1:hardware/lnb-v1/V1.lock.json"),
                             LOCK.read_bytes(), "V1 tag is immutable")
        names = git("ls-files","-z","hardware/lnb-v1/").decode().split("\0")
        tracked = {s.removeprefix("hardware/lnb-v1/") for s in names if s}
        frozen = {s for s in tracked if s.startswith(("pcb/","fabrication/"))
                  and "/simulation/history/" not in s} | {"README.md","design.md"}
        self.assertEqual(frozen, set(lock["sha256"]))
        for name, digest in lock["sha256"].items():
            self.assertEqual(hashlib.sha256((HW/name).read_bytes()).hexdigest(),digest,name)
        drc = json.loads((REVIEW/"V1-drc.json").read_bytes())
        self.assertEqual(drc["revision"],lock["revision"])
        self.assertEqual(drc["release_gates"],lock["release_gates"])
        self.assertEqual(drc["release_gates"]["prototype_order"],"PENDING_DFM_AND_PARTS")
        self.assertCountEqual(drc["blocked_by"],sum(drc["open_items_by_stage"].values(),[]))
        self.assertEqual(drc["items"],[])
        self.assertEqual(drc["erc_items"],[])

    def test_consistency(self):
        from test_pcb import records
        project = next(PCB.rglob("*.eprj3"))
        self.assertEqual(json.loads(project.read_bytes())["name"],"SpaceLibre-LNB-RF-V1")
        silk = {(v["layerId"]," ".join(v["text"].split())) for k,_,v in records()
                if k=="STRING" and "KU LNB" in v["text"]}
        self.assertEqual(silk,{(3,"KU LNB / V1"),(4,"KU LNB / V1")})
        with (PCB/"V1-bom.csv").open(encoding="utf8") as f:
            tally = Counter(re.match("[A-Z]+",r["ref"])[0] for r in csv.DictReader(f))
        self.assertEqual(tally,dict(C=70,R=31,U=15,J=4,D=2,S=2,G=1,FL=1))
        report = (REVIEW/"README.md").read_text("utf8")
        for prefix in ("C","R","U","J"):
            self.assertRegex(report,rf"(?m)^\|{prefix} [^|]+\|{tally[prefix]}\|$")
        with (PCB/"V1-pins.csv").open(encoding="utf8") as f:
            pins = {r["ref"]+"."+r["pin"]:r["net"] for r in csv.DictReader(f)}
        for net, group in (("D3V3","U9.5 R40.1 U19.5"),("V3_CLK","R40.2 G1.4 U5.8"),
                           ("V3_RX","U4.1 U17.16 U18.16")):
            self.assertEqual({pins[x] for x in group.split()},{net})
        heat = json.loads((REVIEW/"simulation/heating/summary.json").read_bytes())
        cases = {x["name"]:x for x in heat["sensitivity"] + heat["cases"] if "pad_C" in x}
        release = (REVIEW/"design-review.md").read_text("utf8")
        for key in ("typical","hot_still","hot_still_plate4_R3"):
            self.assertIn(f"{cases[key]['pad_C']['G1']:.1f} °C",release)
        power = (REVIEW/"power-window.md").read_text("utf8")
        self.assertIn(f"{cases['typical']['usb_A']*1000:.0f} mA",power)

    def test_current_docs(self):
        files = {f for f in git("ls-files","-z").decode().split("\0") if f}
        for name in sorted(files):
            self.assertNotRegex(name,r"(?i)(?:^|[/_-])a4(?=[_./-])")
            if not name.endswith(".md") or name=="CHANGELOG.md":
                continue
            source = ROOT/name
            doc = source.read_text("utf8")
            self.assertNotRegex(doc,r"(?i)(?<![a-z0-9])a4(?![a-z0-9])")
            for link in re.findall(r"\]\(([^)]+)\)",doc):
                if urlsplit(link).scheme:
                    continue
                filename, _, anchor = unquote(link).partition("#")
                path = (source.parent/filename).resolve() if filename else source
                self.assertIn(path.relative_to(ROOT).as_posix(),files,(name,link))
                if anchor and path.suffix==".md":
                    headings = re.findall(r"^#+ (.+)$",path.read_text("utf8"),re.M)
                    self.assertIn(anchor.lower(),[re.sub(r"[^\w -]","",x.lower()).replace(" ","-")
                                                  for x in headings],(name,link))
