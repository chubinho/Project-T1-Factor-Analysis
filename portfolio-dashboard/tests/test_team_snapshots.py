"""Контроль импорта по минимальным синтетическим файлам и по отдельной локальной выгрузке."""
import csv
import json
import math
import os
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
from zipfile import ZipFile

from factor_analysis.portfolio import compare, discount_factor, scenario_result, scenarios, snapshot
from factor_analysis.portfolio_dashboard import build_portfolio_dashboard
from factor_analysis.portfolio_data import demo_raw, validate
from factor_analysis.team_snapshots import load_team_archive, load_team_snapshots

try:
    import pyarrow as pa
    import pyarrow.parquet as pq
except ImportError:
    pa = pq = None


def epoch(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


def write_parquet(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path)


@unittest.skipIf(pa is None, "Parquet: установите дополнительную зависимость .[team]")
class TeamImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.specs = [self.make_snapshot("A", "2026-01-01"), self.make_snapshot("B", "2026-01-15")]

    def make_snapshot(self, name, day):
        root = self.root / name
        root.mkdir()
        run, batch, task = map(str, (uuid4(), uuid4(), uuid4()))
        status = {"run_id": run, "snapshot_id": name, "portfolio_id": "control", "report_dttm": day,
                  "state": "succeeded", "results_ready": True, "total_deals": 1, "total_batches": 1,
                  "curves_uri": "DO_NOT_EXPORT", "source_etag": "DO_NOT_EXPORT"}
        (root / "status.json").write_text(json.dumps(status))
        ds = [{"report_dttm": epoch(day), "deal_report_dttm": epoch(day), "discriminator": 2,
               "deal_id": 901, "currency_id": 643, "current_principal_amt": 1000.0,
               "deal_dttm": epoch("2026-01-01"), "maturity_dttm": epoch("2026-02-01"),
               "rate_type_cd": 1, "interest_rate": .12, "day_convention_cd": 3}]
        write_parquet(root/"deals.parquet", ds)
        terms, rates = [0.01, 1.0], [.10, .20]
        df = [math.exp(-t*r)*100 for t,r in zip(terms,rates)]
        write_parquet(root/"curves.parquet", [{"bucket_id":i, "tenor_years":t, "scenario_code":sc, "df":v}
                                             for sc in ("base","stress") for i,t,v in zip((1,2),terms,df)])
        metadata = self.root/f"{name}.csv"
        with metadata.open("w", newline="") as file:
            w = csv.writer(file)
            w.writerow(["curve_date","currency","tenor_years","rate_percent_per_annum","curve_id","revision"])
            for t,r in zip(terms,rates):
                w.writerow([day,"RUB",t,r*100,"20" if name=="A" else "33",1])
        base = {"run_id":run,"batch_id":batch,"task_id":task,"deal_id":901,"date":"2026-02-01",
                "balance_after":0.0,"days":31}
        cash = [{**base,"type":"interest","amount":round(1000*.12*31/365,6)}, {**base,"type":"close","amount":1000.0}]
        # CF "days" накоплены от начала процентного периода, PV "days" от даты оценки.
        term_days = (date(2026,2,1)-date.fromisoformat(day)).days
        factor = df[0]/100 + ((term_days/365-terms[0])/(terms[1]-terms[0]))*(df[1]-df[0])/100
        pv = [{**row,"days":term_days,"scenario_code":"base","pv":row["amount"]*factor} for row in cash]
        pv += [{**row,"scenario_code":"stress","pv":999999.0} for row in pv]
        for i,row in enumerate(cash):
            write_parquet(root/f"cf_projection/run_id={run}/task_id={task}/part-{i}.parquet",[row])
        for i,row in enumerate(pv):
            write_parquet(root/f"pv_projection/run_id={run}/batch_id={batch}/part-{i}.parquet",[row])
        return day,root,metadata

    def ds(self):
        return load_team_snapshots(self.specs,"synthetic-control")

    def rewrite_file(self, path, mutate):
        rows = pq.ParquetFile(path).read().to_pylist()
        mutate(rows)
        write_parquet(path,rows)

    def test_shards_base_and_df(self):
        dataset = self.ds()
        audit = dataset.manifest["team_import"][0]
        self.assertTrue(audit["pass"])
        self.assertEqual((audit["cf_files"],audit["pv_files"],audit["base_pv_events"],audit["ignored_pv_scenario_rows"]),(2,4,2,2))
        self.assertAlmostEqual(audit["difference"],0,places=9)
        self.assertNotAlmostEqual(audit["computed_pv"],audit["legacy_rate_pv"],places=3)
        self.assertFalse(audit["run_index_verified"])
        curve = dataset.curves[dataset.dates[0]]
        self.assertEqual(discount_factor(curve,.001),curve["discount_factors"][0])
        self.assertEqual(discount_factor(curve,3),curve["discount_factors"][-1])
        self.assertAlmostEqual(discount_factor(curve,.505),sum(curve["discount_factors"])/2)

    def test_reconcile_and_unchanged_future_schedule(self):
        ds = self.ds()
        a,b = [snapshot(ds, d) for d in ds.dates]
        comp = compare(a,b)
        self.assertEqual(comp["counts"],{"common":1,"new":0,"exited":0,"excluded":0})
        self.assertAlmostEqual(comp["components"]["flows"],0)
        self.assertAlmostEqual(sum(comp["components"].values()),comp["delta"])
        self.assertEqual(comp["deals"][0]["schedule_comparison"]["changed_keys"],0)
        scope=scenarios(b)["scopes"]["901"]
        self.assertTrue(scope["eligible"])
        joint=scenario_result(scope,100,100)
        self.assertAlmostEqual(joint["v00"],b["deals"]["901"]["pv"])
        self.assertAlmostEqual(joint["delta"],joint["market_effect"]+joint["contract_effect"]+joint["interaction"])
        self.assertLess(joint["market_effect"],0)
        self.assertGreater(joint["contract_effect"],0)
        self.assertNotEqual(joint["interaction"],0)

    def test_incompatible_contract_is_not_rebuilt(self):
        ds = self.ds()
        b=snapshot(ds,ds.dates[-1])
        loan=b["deals"]["901"]
        next(x for x in loan["flows"] if x["flow_type"]=="interest")["accrual_days"]=99
        result=scenarios(b)["scopes"]["901"]
        self.assertFalse(result["eligible"])
        self.assertEqual(set(result["values"][0]),{0})

    def test_bad_currency(self):
        self.rewrite_file(self.specs[0][1]/"deals.parquet",lambda rows: rows[0].update(currency_id=840))
        with self.assertRaisesRegex(ValueError,"currency_id"):
            self.ds()

    def test_bad_date(self):
        self.rewrite_file(self.specs[0][1]/"deals.parquet",lambda rows: rows[0].update(report_dttm=0))
        with self.assertRaisesRegex(ValueError,"report_dttm"):
            self.ds()

    def test_mixed_run(self):
        file=next((self.specs[0][1]/"cf_projection").rglob("*.parquet"))
        self.rewrite_file(file,lambda rows: rows[0].update(run_id=str(uuid4())))
        with self.assertRaisesRegex(ValueError,"run_id"):
            self.ds()

    def test_duplicate_event(self):
        file=next((self.specs[0][1]/"cf_projection").rglob("*.parquet"))
        self.rewrite_file(file,lambda rows: rows.append(dict(rows[0])))
        with self.assertRaisesRegex(ValueError,"дубликат события"):
            self.ds()

    def test_curve_wrong_units(self):
        file=self.specs[0][1]/"curves.parquet"
        self.rewrite_file(file,lambda rows: [row.update(df=row["df"]/100) for row in rows])
        with self.assertRaisesRegex(ValueError,"масштаб/версию"):
            self.ds()

    def test_wrong_curve_version_in_index(self):
        ds=self.ds()
        idx=self.root/"index.json"
        rows=[{"date":a["as_of"],"run_id":a["run_id"],"snapshot_id":a["snapshot_id"],
               "portfolio_id":a["portfolio_id"],"curve_id":a["curve_id"],"curve_revision":a["curve_version"],
               "pv":-999999} for a in ds.manifest["team_import"]]
        idx.write_text(json.dumps(rows))
        verified=load_team_snapshots(self.specs,run_index=idx)
        self.assertTrue(all(x["run_index_verified"] for x in verified.manifest["team_import"]))
        self.assertGreater(verified.manifest["team_import"][0]["computed_pv"],0)
        rows[0]["curve_revision"]=2
        idx.write_text(json.dumps(rows))
        with self.assertRaisesRegex(ValueError,"curve_revision"):
            load_team_snapshots(self.specs,run_index=idx)

    def test_incomplete_flow_excluded(self):
        file=next((self.specs[1][1]/"cf_projection").rglob("*.parquet"))
        file.unlink()
        ds=self.ds()
        self.assertFalse(ds.manifest["team_import"][1]["pass"])
        self.assertFalse(ds.manifest["valuation_dates"][ds.dates[1]])
        a,b=[snapshot(ds,d) for d in ds.dates]
        self.assertEqual(compare(a,b)["counts"]["excluded"],1)

    def test_date_cutoff(self):
        root=self.specs[0][1]
        file=next((root/"cf_projection").rglob("*.parquet"))
        def add(rows):
            source=rows[0]
            rows.append({**source,"date":"2026-01-01","type":"principal","amount":888.0,"days":0})
        self.rewrite_file(file,add)
        ds=self.ds()
        a=ds.manifest["team_import"][0]
        self.assertTrue(a["pass"])
        self.assertEqual(a["past_cf_events"],1)
        self.assertEqual(len(snapshot(ds,ds.dates[0])["deals"]["901"]["flows"]),2)

    def test_unconfirmed_prepayment(self):
        file=next((self.specs[0][1]/"cf_projection").rglob("*.parquet"))
        self.rewrite_file(file,lambda rows: rows.append({**rows[0],"type":"prepayment","amount":123.0}))
        ds=self.ds()
        self.assertFalse(ds.manifest["team_import"][0]["complete"])
        self.assertAlmostEqual(ds.manifest["team_import"][0]["difference"],0,places=9)
        a=snapshot(ds,ds.dates[0])
        self.assertTrue(a["deals"]["901"]["warning"])
        self.assertFalse(scenarios(a)["scopes"]["901"]["eligible"])

    def test_zip_reads_data_and_rejects_traversal(self):
        archive_path=self.root/"source.zip"
        with ZipFile(archive_path,"w") as archive:
            for path in self.root.rglob("*"):
                if path.is_file() and path!=archive_path:
                    archive.write(path,path.relative_to(self.root))
            archive.writestr("ignored.py","raise RuntimeError('не выполнять')")
        specs=[(day,root.name,meta.name) for day,root,meta in self.specs]
        good=load_team_archive(archive_path,specs,"synthetic-control")
        self.assertTrue(good.manifest["team_import"][0]["pass"])
        self.assertEqual(len(good.manifest["archive_sha256"]),64)
        with ZipFile(archive_path,"a") as archive:
            archive.writestr("../outside.json","{}")
        with self.assertRaisesRegex(ValueError,"недопустимый относительный путь"):
            load_team_archive(archive_path,specs,"synthetic-control")

    def test_no_raw_status_urls_or_fake_history_in_html(self):
        out=self.root/"output"
        html=build_portfolio_dashboard(out,team_specs=self.specs,team_kind="synthetic-control").read_text()
        self.assertNotIn("DO_NOT_EXPORT",html)
        payload=json.loads(html.split('id="data">',1)[1].split("</script>",1)[0])
        self.assertEqual(payload["history"]["status"],"insufficient")
        self.assertEqual(payload["history"]["observed_transitions"],1)
        self.assertTrue(payload["comparisons"]["2026-01-01/2026-01-15"]["ranking"])
        self.assertTrue((out/"comparison.json").exists())


class CompositionTests(unittest.TestCase):
    def test_new_and_explicit_close_separate_demo(self):
        ds=validate(demo_raw(small=True),"Отдельный синтетический пример")
        a,b=[snapshot(ds,d) for d in ds.dates]
        result=compare(a,b)
        self.assertEqual(result["counts"],{"common":2,"new":1,"exited":1,"excluded":0})
        self.assertGreater(result["components"]["new"],0)
        self.assertLess(result["components"]["exited"],0)
        self.assertAlmostEqual(sum(result["components"].values()),result["delta"],places=6)


@unittest.skipUnless(pa and (os.environ.get("T1_TEAM_INPUT") or os.environ.get("T1_TEAM_ARCHIVE")),
                     "передайте локальный ZIP в T1_TEAM_ARCHIVE или каталог в T1_TEAM_INPUT")
class ProvidedSnapshotsTests(unittest.TestCase):
    @unittest.skipUnless(os.getenv("T1_CURVES") and os.getenv("T1_TEAM_ARCHIVE"), "нужны оба архива")
    def test_paired_navigation(self):
        specs = [(day, "compose_" + side, f"base_curve_RUB_{day}.csv")
                 for side, day in (("A", "2026-11-20"), ("B", "2026-12-09"))]
        with TemporaryDirectory() as out:
            page = build_portfolio_dashboard(out, curve_history=os.environ["T1_CURVES"],
                team_specs=specs, team_archive=os.environ["T1_TEAM_ARCHIVE"],
                team_kind="synthetic-control", team_run_index="compose_two_dates.json", book_size=2)
            main = page.read_text()
            control = (page.parent / "control/index.html").read_text()
            self.assertIn('id="open-control" href="control/index.html"', main)
            self.assertIn('id="return-main" href="../index.html"', control)
            self.assertNotIn('id="return-main" href=', main)
            self.assertNotIn('id="open-control" href=', control)

    def test_controls(self):
        specs=[(day,f"compose_{side}",f"base_curve_RUB_{day}.csv")
               for side,day in (("A","2026-11-20"),("B","2026-12-09"))]
        if os.environ.get("T1_TEAM_ARCHIVE"):
            ds=load_team_archive(os.environ["T1_TEAM_ARCHIVE"],specs,"synthetic-control","compose_two_dates.json")
        else:
            p=Path(os.environ["T1_TEAM_INPUT"])
            ds=load_team_snapshots([(d,p/root,p/meta) for d,root,meta in specs],
                                   "synthetic-control",p/"compose_two_dates.json")
        a,b=[snapshot(ds,day) for day in ds.dates]
        c=compare(a,b)
        self.assertTrue(c["complete"])
        self.assertEqual(c["counts"],{"common":10,"new":0,"exited":0,"excluded":0})
        for key,expected in (("pv_a",1474458.19),("pv_b",1221658.83),("delta",-252799.36)):
            self.assertAlmostEqual(c[key],expected,delta=.01)
        self.assertLess(abs(c["components"]["residual"]),.01)
        audit_a,audit_b=ds.manifest["team_import"]
        self.assertEqual([(x["curve_id"],x["curve_version"],x["cf_events"],x["base_pv_events"]) for x in (audit_a,audit_b)],
                         [("20","1",120,120),("33","1",100,100)])
        for audit in (audit_a,audit_b):
            self.assertTrue(audit["pass"])
            self.assertTrue(audit["run_index_verified"])
            self.assertTrue(all(abs(row["difference"])<=.01 for row in audit["per_deal"].values()))
            self.assertGreater(abs(audit["legacy_rate_pv"]-audit["computed_pv"]),1)
        detail=next(x for x in c["deals"] if x["deal_id"]=="901")
        self.assertEqual(detail["schedule_comparison"]["passed"]["principal"],20000)
        self.assertEqual(detail["schedule_comparison"]["changed_keys"],0)
        self.assertEqual(a["deals"]["901"]["outstanding"]-b["deals"]["901"]["outstanding"],20000)
        scopes=scenarios(b)
        self.assertEqual(scopes["portfolio"]["eligible_count"],10)
        joint=scenario_result(scopes["scopes"]["901"],100,100)
        self.assertAlmostEqual(joint["v00"],99727.25,delta=.01)
        self.assertAlmostEqual(joint["interaction"],-.400226,delta=.0001)
