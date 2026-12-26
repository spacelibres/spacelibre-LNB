"""Independent replay of the archived A4 thermal run. No simulator required."""
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT/'hardware/lnb-v1/pcb'
OUT = PCB/'A4-review/simulation/heating'
NAMES = ['pin_sum', 'typical', 'power_max', 'hot_still', 'low_supply', 'hot_cooled', 'rf_off']


def read(file):
    with (OUT/file).open(encoding='utf8') as stream:
        return list(csv.DictReader(stream))


class Heating(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((OUT/'summary.json').read_text('utf8'))
        cls.cases = cls.data['cases']

    def test_clock_simulation_envelope(self):
        import itertools
        def samples(name):
            with (OUT.parent/name).open(encoding="ascii") as src:
                items = list(csv.DictReader(src))
            table = {}
            for row in items:
                key = tuple(int(row[k]) for k in ("duty_pct","driver_ohm","load_pf","edge_ns"))
                self.assertNotIn(key,table)
                self.assertEqual([row["mid_rises"],row["mid_falls"]],["1","1"])
                self.assertGreater(min(float(row["high_ns"]),float(row["low_ns"])),7)
                self.assertEqual([row["fpc_rises"],row["fpc_falls"]],["1","1"])
                self.assertTrue(45 <= float(row["duty_hse_pct"]) <= 55)
                self.assertAlmostEqual(float(row["duty_hse_pct"]),key[0],delta=.0001)
                table[key] = float(row["duty_fpc_pct"])
            return table
        coarse = samples("clock.csv")
        self.assertEqual(set(coarse),set(itertools.product((45,50,55),(15,30),(1,10,30),(1,3))))
        outside = [k for k,v in coarse.items() if not 45 <= v <= 55]
        # The isolated J4 load still fails four cases against the HSE comparison limits.
        self.assertEqual(set(outside),set(itertools.product((45,55),(30,),(30,),(1,3))))
        self.assertTrue(all(k[2]==30 and k[0]!=50 for k in outside))
        fine = samples("clock-fine.csv")
        self.assertEqual(set(fine),{(45,30,30,3),(55,30,30,3)})
        for k,v in fine.items():
            self.assertAlmostEqual(coarse[k],v,delta=.0001)
            self.assertFalse(45 <= v <= 55)
        self.assertLess(self.cases[1]["pad_C"]["G1"],75)
        self.assertGreater(self.cases[3]["pad_C"]["G1"],75)

    def test_inputs_and_graph(self):
        self.assertIs(self.data['hardware_run'], False)
        self.assertEqual(self.data['kind'], 'simulation')
        self.assertEqual([c['name'] for c in self.cases], NAMES)
        for path, sha in self.data['inputs'].items():
            self.assertEqual(hashlib.sha256((ROOT/path).read_bytes()).hexdigest(), sha, path)
        pcb = PCB/'SpaceLibre-LNB-RF-A4/pcb/PCB1.epcb2'
        self.assertEqual(hashlib.sha256(pcb.read_bytes()).hexdigest(), self.data['pcb_sha256'])
        build = subprocess.check_output(['cargo', 'build', '--locked', '--features', 'mcp',
                                         '--bin', 'lnb-mcp', '--message-format=json'], cwd=ROOT, text=True)
        exe = next(x['executable'] for x in map(json.loads, build.splitlines())
                   if x.get('executable') and x['target']['name'] == 'lnb-mcp')
        calls = [dict(id=0, method='initialize', params={'protocolVersion':'2025-06-18'}),
                 dict(method='notifications/initialized')]
        for i in range(8):
            calls.append(dict(id=i+1, method='tools/call',
                              params=dict(name='lnb_thermal', arguments=dict(scenario=i))))
        reply = subprocess.check_output([exe], cwd=ROOT, text=True,
                                        input=''.join(json.dumps(dict(jsonrpc='2.0', **q))+'\n' for q in calls))
        results = [json.loads(json.loads(x)['result']['content'][0]['text'])['result']
                   for x in reply.splitlines()[1:]]
        self.assertEqual(len(results), 8)
        for item in results:
            self.assertIs(item['hardware_run'], False)
            self.assertEqual(item['pcb_sha256'], self.data['pcb_sha256'])
        for item,c in zip(results[1:],self.cases):
            self.assertEqual(item['kind'], 'simulation')
            self.assertEqual(item['case']['name'], c['name'])
            for k in ('board_W','usb_A','top_max_C'):
                self.assertAlmostEqual(item['case'][k], c[k], places=9)
        g = results[0]
        nodes = g['nodes_um']
        self.assertEqual((len(nodes),len(g['edges']),len(g['arc_degrees'])),(947,947,323))
        self.assertEqual(len(set(g["land_edges"])),41)
        from test_pcb import records
        rails = {edge[0] for edge in g['edges']}
        def end(v, key):
            # Rust f64::round breaks exact half-micrometre ties away from zero.
            def um(x):
                return int(math.copysign(math.floor(abs(x*25.4)+.5),x))
            return (v['layerId'], *(um(v[key+c]) for c in 'XY'))
        arcs = {(v['netName'], end(v,'start'), end(v,'end')):v['angle']
                for k,_,v in records() if k=='ARC' and v['netName'] in rails}
        parent = list(range(len(nodes)))
        def root(i):
            while parent[i] != i:
                i = parent[i]
            return i
        for idx,(rail,i,j,r,w) in enumerate(g['edges']):
            self.assertGreater(r,0)
            a,b = nodes[i],nodes[j]
            if idx in g["land_edges"]:
                self.assertEqual(w,128)
                self.assertLessEqual(math.dist(a[1:],b[1:]),200)
                self.assertNotIn(str(idx),g["arc_degrees"])
            if w:
                self.assertEqual(a[0],b[0])
                degrees = arcs.pop((rail,tuple(a),tuple(b)),0)
                self.assertEqual(g['arc_degrees'].get(str(idx),0),degrees)
                theta = math.radians(abs(degrees))
                length = math.dist(a[1:],b[1:])
                if theta:
                    length *= theta / math.sqrt(2 - 2*math.cos(theta))
                self.assertAlmostEqual(r,1.724e-8 * length*1e-6 /
                                       (w*1e-12 * {1:35,16:15.2}[a[0]]), places=10)
            else:
                self.assertEqual(a[1:],b[1:])
                self.assertEqual({a[0],b[0]},{1,16})
                self.assertTrue(0.0012 < r < 0.0014)
            parent[root(i)] = root(j)
        self.assertFalse(arcs)
        groups = {(rail,root(i)) for rail,i,*_ in g['edges']}
        self.assertEqual(len(groups),8)
        self.assertEqual(len({root(i) for i in parent}),8)
        probe = json.loads((PCB/'A4-review/A4-probe.json').read_text('utf8'))
        for row in probe['pins']['rows']:
            if row[6] in self.cases[1]['rail_W']:
                j = g['pin_nodes'][row[1]]
                self.assertIn((row[6],root(j)),groups)
                self.assertLess(math.dist(nodes[j][1:],[row[2]*25.4,row[3]*25.4]),81)

    def test_usb_reference_with_and_without_rf(self):
        cycle = read(OUT/"clock-shutdown.csv")
        self.assertEqual(len(cycle),300)
        times = [float(x["ms"]) for x in cycle]
        self.assertTrue(all(i<j for i,j in zip(times,times[1:])))
        for row,t in zip(cycle,times):
            if t>=2:
                for pin in ("G1_V","U5_V"):
                    self.assertGreater(float(row[pin]),3.15)
            if 21.1<=t<=22.9:
                self.assertEqual(float(row["internal_reference_enable"]),1)
                self.assertGreater(float(row["V5_V"]),4.5)
            if t>=23.1:
                self.assertEqual(float(row["internal_reference_enable"]),0)
            if t>=29:
                self.assertLess(float(row["V5_V"]),.1)
        for c in self.cases:
            self.assertLess(c["u9_peak_A"],.5)
            self.assertGreater(min(c["g1_min_2_30_V"],c["u5_min_2_30_V"]),3.15)
            self.assertAlmostEqual(c["W"]["G1"],c["g1_V"]**2/600)
        off=self.cases[6]
        self.assertGreater(off["W"]["U5"],0)
        self.assertEqual(sum(off["W"][n] for n in ("R39","R11","R12","U2")),0)
        self.assertGreater(self.cases[1]["W"]["R39"],0)

    def test_energy_and_mutual_heating(self):
        components, routes, coupling, times = map(read,('components.csv','routes.csv','coupling.csv','temperature.csv'))
        # Match the human-readable time table to the archived simulation.
        report = (OUT/'README.md').read_text('utf8').splitlines()
        i = next(i for i, line in enumerate(report) if line.startswith('|时间|典型 U2|')) + 2
        snapshots = {(r['case'], float(r['time_s'])): r for r in times}
        columns = [(1, 'U2'), (1, 'U1'), (1, 'U4'), (2, 'U2'), (3, 'U2')]
        for offset, second in enumerate([1, 10, 60, 300, 600, None]):
            cells = ['稳态' if second is None else f'{second} s']
            for case, ref in columns:
                row = self.cases[case]
                sample = row['pad_C'] if second is None else snapshots[row['name'], second]
                cells.append(f'{float(sample[ref]):.1f}')
            self.assertEqual(report[i + offset], '|' + '|'.join(cells) + '|')
        for c in self.cases:
            def rows(table):
                return [r for r in table if r['case']==c['name']]
            self.assertAlmostEqual(c['usb_V']*c['usb_A'],c['board_W'],places=5)
            self.assertAlmostEqual(c['board_W'],c['heat_rejected_W'],places=7)
            self.assertLess(abs(c['balance_error_uJ']),5*c['cap_mJ'])
            self.assertAlmostEqual(sum(float(x['steady_W']) for x in rows(components)),c['board_W'],places=7)
            self.assertAlmostEqual(sum(float(x['energy_0_30_mJ']) for x in rows(components)),c['board_mJ_0_30'],places=6)
            self.assertEqual(len(rows(routes)),947)
            losses = dict.fromkeys(c['rail_W'],0.)
            for x in rows(routes):
                losses[x['rail']] += float(x['current_A'])**2*float(x['R_ohm'])
            for k,w in losses.items():
                self.assertAlmostEqual(w,c['rail_W'][k],places=8)
            self.assertAlmostEqual(sum(losses.values()),c['W']['copper'],places=8)
            for ref,temp in c['pad_C'].items():
                self.assertAlmostEqual(temp-c['ambient_C'],sum(float(x[ref]) for x in rows(coupling)),places=6)
                self.assertLessEqual(temp,c['top_max_C'])
            self.assertEqual(float(rows(times)[-1]['time_s']),600)
            self.assertLessEqual(float(rows(times)[-1]['top_max_C']),c['top_max_C']+.001)
        typ = self.cases[1]
        self.assertAlmostEqual(typ['W']['U2'],1.35,places=7)
        self.assertAlmostEqual(self.cases[2]['W']['U2'],1.50,places=7)
        self.assertEqual(self.cases[6]['W']['U2'],0)
        self.assertLess(self.cases[5]['top_max_C'],self.cases[3]['top_max_C'])
        self.assertLess(math.dist(typ['peak_xy_mm'],(30,23.5)),3.3)
        tests = {x['name']:x for x in self.data['sensitivity']}
        self.assertLess(tests['plate3']['top_max_C'],tests['plate1']['top_max_C'])
        for ix in (3,4):
            for r in (2,3,5):
                plate = tests[f'{self.cases[ix]["name"]}_plate4_R{r}']
                self.assertAlmostEqual(plate['plate_C']-50,r*plate['plate_W'],places=6)
                self.assertAlmostEqual(plate['heat_rejected_W'],self.cases[ix]['board_W'],places=6)
                self.assertLess(plate['pad_C']['G1'],75)
                self.assertGreater(self.cases[ix]['pad_C']['G1'],75)
        for r in (3,8):
            plate = tests[f'plate3_R{r}']
            self.assertAlmostEqual(plate['plate_C']-50,r*plate['plate_W'],places=6)
            self.assertAlmostEqual(plate['heat_rejected_W'],self.cases[3]['board_W'],places=6)
        for k in ('board_W','usb_peak_A','u12_peak_W','u12_mJ_0_30','u2_all_3V2_ms'):
            self.assertLess(abs(tests['half_step'][k]/typ[k]-1),.01)
