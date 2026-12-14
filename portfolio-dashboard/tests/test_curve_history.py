import base64
import csv
import gzip
import hashlib
import io
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from factor_analysis.curve_history import build_history, curve_attribution, read_curves
from factor_analysis.portfolio import compare, scenario_result, scenarios, snapshot
from factor_analysis.portfolio_assistant import select_ids
from factor_analysis.portfolio_dashboard import build_portfolio_dashboard


def fixture(path, bad_hash=False, unit="percent_per_annum", scenario="base", repeat=False):
    dates = ["2026-10-23", "2026-11-20", "2026-12-11"]
    content = io.StringIO()
    writer = csv.writer(content)
    writer.writerow("curve_date currency_code bucket_no tenor_years rate_percent_per_annum rate_unit scenario curve_id "
                    "curve_revision curve_run_id source curve_code methodology_code methodology_version engine_version".split())
    items = []
    for i, day in enumerate(dates, 1):
        for j, t in enumerate([.0028, .5, 2, 25], 1):
            writer.writerow([day,"RUB",1 if repeat else j,t,10+i,unit,scenario,i,1,i,"test","z","m",1,"eng"])
        items.append(dict(curve_date=day,points=4,curve_id=i,revision=1,curve_run_id=i))
    meta = dict(csv_file="data.csv", currency="RUB", scenario="base", rate_unit="percent_per_annum",
                tenor_unit="years", dates_count=3, points_per_date=4, data_rows=12, dates=items,
                first_date=dates[0], last_date=dates[-1])
    sources = {"manifest.json":json.dumps(meta).encode(), "data.csv":content.getvalue().encode("utf-8-sig")}
    with ZipFile(path,"w") as archive:
        for name, raw in sources.items():
            archive.writestr(name,raw+(b"extra" if bad_hash else b""))
        archive.writestr("SHA256SUMS.txt","".join(hashlib.sha256(raw).hexdigest()+"  "+name+"\n"
                                                  for name,raw in sources.items()))


class HistoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root/"curves.zip"
        fixture(self.path)

    def test_calendar_replay(self):
        ds = build_history(self.path, 20, 1)
        self.assertEqual(ds, build_history(self.path, 20, 1))
        self.assertNotEqual(ds, build_history(self.path, 20, 2))
        snaps = [snapshot(ds,d) for d in ds.dates]
        for snap in snaps:
            model = scenarios(snap)["portfolio"]
            self.assertEqual(model["eligible_count"],model["valued_count"])
            self.assertGreater(model["values"][-100][0],model["values"][100][0])
        c = compare(snaps[0],snaps[-1])
        self.assertEqual(c["counts"],dict(new=2,exited=2,common=16,excluded=0))
        for item in c["deals"]:
            if item["status"]=="common":
                flow = item["schedule_comparison"]
                self.assertEqual(flow["changed_keys"],0)
                left,right = [snap["deals"][item["deal_id"]] for snap in (snaps[0],snaps[-1])]
                self.assertAlmostEqual(left["outstanding"]-right["outstanding"],flow["passed"]["principal"],places=6)

    def test_interpolation_and_attribution(self):
        ds=build_history(self.path, 10)
        a,b = [snapshot(ds,d) for d in (ds.dates[0],ds.dates[-1])]
        self.assertAlmostEqual(a["curve"]["discount_factors"][1],math.exp(-.11*.5))
        direct=curve_attribution(a,b,compare(a,b))
        reverse=curve_attribution(b,a,compare(b,a))
        self.assertAlmostEqual(sum(direct),compare(a,b)["components"]["curve"],places=6)
        self.assertEqual(reverse,[-x for x in direct])
        self.assertEqual(curve_attribution(a,a,compare(a,a)),[0]*4)

    def test_bad_inputs(self):
        for case in [dict(bad_hash=True),dict(unit="decimal"),dict(scenario="up"),dict(repeat=True)]:
            with self.subTest(case=case):
                fixture(self.path,**case)
                with self.assertRaises(ValueError):
                    read_curves(self.path)
        with ZipFile(self.path,"a") as z:
            z.writestr("../bad.txt","bad")
        with self.assertRaisesRegex(ValueError,"путь"):
            read_curves(self.path)

    def test_compressed_html(self):
        page=build_portfolio_dashboard(self.root/"out",curve_history=self.path,book_size=10)
        text=page.read_text()
        encoded=json.loads(text.split('id="data">',1)[1].split('</script>')[0])
        data=json.loads(gzip.decompress(base64.b64decode(encoded)))
        self.assertEqual(len(data["comparisons"]),9)
        self.assertEqual(data["history"]["status"],"insufficient")
        self.assertNotIn(str(self.root),text)
        self.assertNotIn("__CHARTS__",text)
        self.assertIn("Карта сценариев",text)
        self.assertNotIn('content="enabled"',text)

    def test_factor_drilldown_and_totals(self):
        page = build_portfolio_dashboard(self.root/"out", curve_history=self.path, book_size=10)
        text = page.read_text()
        encoded = json.loads(text.split('id="data">', 1)[1].split('</script>')[0])
        data = json.loads(gzip.decompress(base64.b64decode(encoded)))
        for c in data["comparisons"].values():
            amounts = [item["amount"] for item in c["ranking"]]
            self.assertEqual(list(map(abs, amounts)), sorted(map(abs, amounts), reverse=True))
            self.assertAlmostEqual(sum(amounts)+c["components"]["residual"], c["delta"])
            for item in c["ranking"]:
                key = item["factor"]
                total = math.fsum(d["contribution"] if d["status"] == key else d["factors"].get(key, 0)
                                  for d in c["deals"])
                self.assertAlmostEqual(total, item["amount"])
        self.assertIn('data-period="model"', text)
        self.assertIn('<details class="panel" id="model-check">', text)
        self.assertIn('data-contributor=', text)

    def test_deal_first_navigation_and_scenario_grid(self):
        page = build_portfolio_dashboard(self.root/"out", curve_history=self.path, book_size=10)
        text = page.read_text()
        self.assertIn('aria-controls="scenario" aria-selected="true"', text)
        self.assertIn('aria-controls="compare" aria-selected="false"', text)
        self.assertLess(text.index('id="tab-scenario"'), text.index('id="tab-compare"'))
        first = text.split('<section id="scenario"', 1)[1].split('</section>', 1)[0]
        self.assertIn('id="find-deal"', first)
        self.assertNotIn('id="date-a"', first)
        self.assertNotIn('id="date-b"', first)
        for marker in ("__DEAL_CSS__", "__DEAL_JS__"):
            self.assertNotIn(marker, text)
        encoded = json.loads(text.split('id="data">', 1)[1].split('</script>')[0])
        data = json.loads(gzip.decompress(base64.b64decode(encoded)))
        for day, scenarios_on_day in data["scenarios"].items():
            for key, entry in scenarios_on_day["scopes"].items():
                grid = entry["values"]
                base = data["snapshots"][day]["deals"][key]["pv"]
                self.assertAlmostEqual(grid["0"]["0"], base)
                for m, shifted in grid.items():
                    for k, pv in shifted.items():
                        interaction = pv - grid[m]["0"] - grid["0"][k] + base
                        self.assertAlmostEqual(pv - base, (grid[m]["0"] - base) +
                                               (grid["0"][k] - base) + interaction)
                        if m == "0" or k == "0":
                            self.assertAlmostEqual(interaction, 0)

    def test_assistant_rejects_unverified_claims(self):
        model=Mock()
        facts=[{"id":"time","source":"comparison.components.time","text":"Ход времени +15 ₽"}]
        for invalid in (["bad"],["+999 ₽"],"time",{"id":"time"},[1]):
            model.select.return_value=invalid
            with self.assertRaises(ValueError):
                select_ids(model,"почему",facts)
        model.select.return_value=["time","time"]
        self.assertEqual(select_ids(model,"почему",facts),["time"])

    @unittest.skipUnless(os.getenv("T1_CURVES"),"укажите T1_CURVES")
    def test_supplied_curve_archive(self):
        ds=build_history(os.environ["T1_CURVES"])
        self.assertEqual((len(ds.dates),sum(len(curve["rates"]) for curve in ds.curves.values())),(35,665))
        a,b=[snapshot(ds,day) for day in (ds.dates[0],ds.dates[-1])]
        c=compare(a,b)
        self.assertAlmostEqual(c["delta"],7046926.85,delta=.01)
        self.assertAlmostEqual(sum(curve_attribution(a,b,c)),-317045.49,delta=.01)
        joint=scenario_result(scenarios(b)["portfolio"],100,100)
        self.assertAlmostEqual(joint["interaction"],-8650.35,delta=.01)
        self.assertAlmostEqual(joint["delta"],36392.91,delta=.01)

    def test_assistant_http_without_network(self):
        from unittest.mock import patch
        from factor_analysis.portfolio_assistant import server

        model = Mock()
        model.select.return_value = ["curve"]
        (self.root/"index.html").write_text("<!--LOCAL_ASSISTANT-->")
        with patch("factor_analysis.portfolio_assistant.ThreadingHTTPServer") as constructor:
            server(self.root, model)
        address, handler = constructor.call_args.args
        self.assertEqual(address, ("127.0.0.1", 8765))

        def exchange(method, path, origin="http://127.0.0.1:8765"):
            mock = Mock()
            lookup = Mock(server_port=8765)
            data = json.dumps({"question":"Что изменила кривая?", "facts":[dict(
                id="curve", text="Вклад +3 ₽", source="comparison.components.curve")]}).encode()
            request = (f"{method} {path} HTTP/1.0\r\nHost: 127.0.0.1:8765\r\nOrigin: {origin}\r\n"
                       f"Content-Type: application/json\r\nContent-Length: {len(data)}\r\n\r\n").encode() + data
            mock.makefile.return_value = io.BytesIO(request)
            with patch.object(handler,"log_message"):
                handler(mock, ("127.0.0.1",5555),lookup)
            return b"".join(call.args[0] for call in mock.sendall.call_args_list)

        self.assertIn(b'content="enabled"',exchange("GET","/"))
        self.assertIn(b'404',exchange("GET","/../file"))
        self.assertIn(b'403',exchange("POST","/ask","https://invalid.example"))
        self.assertIn(b'["curve"]',exchange("POST","/ask"))
        model.select.return_value=["unknown"]
        self.assertIn(b'502',exchange("POST","/ask"))
