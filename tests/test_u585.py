"""Check the deployed U7 symbol, pads and linked ARM image, without flashing."""
from collections import defaultdict
import csv
import json
import os
from pathlib import Path
import struct
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "hardware/lnb-v1/pcb"
TARGET = "thumbv8m.main-none-eabihf"


class U585(unittest.TestCase):
    def test_pins(self):
        sch = (PCB / "SpaceLibre-LNB-RF-A4/sch/Schematic1/P1.esch2").read_text("utf8")
        part = defaultdict(dict)
        for line in sch.splitlines():
            if '"partId":"STM32U585CIU6.1"' in line and '"type":"ATTR"' in line:
                x = json.loads(line.split("||")[1].rstrip("|"))
                if x["key"] in ("Pin Name","Pin Number"):
                    part[x["parentId"]][x["key"]] = x["value"]
        pads = {x["Pin Number"]:x["Pin Name"] for x in part.values()}
        with (PCB / "A4-pins.csv").open(encoding="utf8") as f:
            nets = {r["pin"]:r["net"] for r in csv.DictReader(f) if r["ref"]=="U7"}
        with (ROOT/"firmware/board/u7-pins.csv").open(encoding="utf8") as f:
            table = list(csv.DictReader(f))
        self.assertEqual([int(r["pin"]) for r in table],list(range(1,50)))
        self.assertEqual(nets,{r["pin"]:r["net"] for r in table})
        self.assertEqual(pads,{r["pin"]:r["pad"] for r in table})
        self.assertTrue(all(r["role"] for r in table))
        self.assertEqual(list(nets.values()).count("-"),15)

    def test_arm_image(self):
        subprocess.run(["cargo","rustc","--locked","--release","--bin","a4-clock",
                        "--features","u585","--target",TARGET,"--",
                        "-C","link-arg=-Tfirmware/board/a4.ld"],cwd=ROOT,check=True)
        target = ROOT / os.getenv("CARGO_TARGET_DIR","target")
        raw = (target/TARGET/"release/a4-clock").read_bytes()
        h = struct.unpack_from("<16sHHIIIIIHHHHHH",raw)
        self.assertEqual(h[0][:6],b"\x7fELF\x01\x01")
        self.assertEqual(h[1:3],(2,40))
        sections = [struct.unpack_from("<10I",raw,h[6]+i*h[11]) for i in range(h[12])]
        offset = sections[h[13]][4]
        index = {raw[offset+s[0]:].split(b"\0",1)[0]:s for s in sections}
        vector = index[b".vectors"]
        self.assertEqual((vector[3],vector[5]),(0x08000000,640))
        words = struct.unpack_from("<160I",raw,vector[4])
        self.assertEqual(words[:2],(0x20030000,h[4]))
        self.assertEqual(len({words[1],words[2],words[16+45]}),3)
        code = index[b".text"]
        self.assertGreaterEqual(code[3],vector[3]+vector[5])
        self.assertLessEqual(code[3]+code[5],0x08100000)
        for addr in words[1:]:
            self.assertTrue(addr & 1 and code[3] <= addr-1 < code[3]+code[5])
        status = index[b".status"]
        self.assertEqual((status[1],status[3],status[5]),(8,0x20030000,24))
        self.assertEqual({name for name,s in index.items() if s[2]&2 and s[5]},
                         {b".vectors",b".text",b".status"})
