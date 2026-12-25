"""Loopback report service for the authenticated Metabase IRRBB page."""

import argparse
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from .analysis import analyze
from .curve_history import build_calendar
from .data import Config, DataError, load_csv
from .explanation import explain
from .mai_provider import MAIProvider
from .portfolio import snapshot
from .portfolio_assistant import explain as explain_portfolio
from .portfolio_dashboard import dashboard_payload
from .portfolio_metrics import parallel_shift
from .portfolio_data import demo_raw, iso, number, validate
from .shared_curves import (
    BASE_QUERY, CURVE_SOURCE, RECENT_CURVES_QUERY, alternative_demo, mart_curve_records, with_mart_curves,
)
from .synthetic import generate
from .team_runs import normalize_runs

MAX_REQUEST = 4 * 1024 * 1024
MAX_ASSISTANT_REQUEST = 64_000
DASHBOARD_REVISION = "57a341c6e9afff28299c2bdc912d6a93a9be4615"
ASSISTANT_MODES = {"demo", "alternative", "calendar"}
LOG = logging.getLogger(__name__)
REPORT_LOCK = Lock()


class ServiceUnavailable(Exception):
    pass


def query_mart(dates=None):
    dsn = os.getenv("DATABASE_DSN")
    if not dsn:
        raise ServiceUnavailable
    import psycopg

    try:
        with psycopg.connect(dsn, connect_timeout=5,
                             options="-c default_transaction_read_only=on -c statement_timeout=15000") as conn:
            if dates is None:
                return conn.execute(RECENT_CURVES_QUERY).fetchall()
            return conn.execute(BASE_QUERY, (dates,)).fetchall()
    except psycopg.Error as error:
        LOG.warning("Curves query failed (%s)", type(error).__name__)
        raise ServiceUnavailable from None


def check_audited_curves(raw, dataset):
    """Keep independent PV audit tied to the exact input discount factors."""
    original = validate(raw, "Контрольные кривые")
    for day, expected in original.curves.items():
        current = dataset.curves[day]
        for field in ("tenors", "discount_factors"):
            left, right = expected.get(field, []), current[field]
            if len(left) != len(right) or not all(
                isclose(a, b, rel_tol=1e-6, abs_tol=1e-9) for a, b in zip(left, right)
            ):
                raise DataError(f"{day}: кривая в витрине расходится с кривой контрольного прогона.")


def metric_report(request):
    with TemporaryDirectory(prefix="metric-report-") as temp:
        directory = Path(temp)
        if request["mode"] == "metric-demo":
            data_path, config_path = generate(directory, entities=80)
            config = Config.load(config_path)
        else:
            data_path = directory / "snapshots.csv"
            data_path.write_text(request["dataset"]["csv"], encoding="utf-8")
            settings = request["dataset"]["config"]
            config = Config(**settings)

        # Bound work on the synchronous UI path. The CLI has its own configurable limits.
        config.trees = 24
        config.stability_runs = 3
        config.permutations = 32
        config.max_evaluation_cells = 2_000_000
        frame, provenance = load_csv(data_path, config)
        provenance["path"] = data_path.name
        if len(frame) > 2500 or len(frame.columns) > 24 or (config.period in frame and frame[config.period].nunique() > 8):
            raise DataError("Для веб-отчёта поддерживается до 2500 строк, 24 колонок и 8 периодов.")
        analysis = analyze(frame, config, provenance)
        provider = None
        if request["mode"] == "metric-demo" and os.getenv("MAI_API_KEY"):
            provider = MAIProvider(os.environ["MAI_API_KEY"],
                                   model=os.getenv("MAI_ANALYSIS_MODEL") or "qwen3.8-flash-next",
                                   ca_file=os.getenv("MAI_CA_FILE") or None, timeout=8)
        explanation = explain(analysis, provider=provider)
        return {"metric": config.target,
                "units": config.units, "difference": analysis["comparison"],
                "factors": analysis["factors"], "reliability": analysis["reliability"]["status"],
                "explanation": explanation["text"], "provider": explanation["provider"],
                "validation": explanation["validation"]}


def mart_calendar():
    rows = query_mart()
    dates = sorted({str(row[0]) for row in rows})
    if len(dates) < 2:
        raise DataError("Для календаря нужны базовые кривые команды 2 хотя бы на две даты.")
    curves = mart_curve_records(dates, rows)
    dataset = build_calendar(curves, 40, 42, f"mart-calendar-{dates[0]}-{dates[-1]}",
                             {"curve_source": CURVE_SOURCE})
    dataset.manifest["curve_source"] = CURVE_SOURCE
    return dataset


def assistant_answer(request):
    key = os.getenv("MAI_API_KEY", "").strip()
    if not key:
        raise ServiceUnavailable("LLM МАИ временно недоступна.")
    provider = MAIProvider(key, model=os.getenv("MAI_ANALYSIS_MODEL") or "qwen3.8-flash-next",
                           ca_file=os.getenv("MAI_CA_FILE") or None, timeout=40)
    return explain_portfolio(provider, request)


def report(request):
    mode = request["mode"]
    if mode in ("metric-demo", "metric-csv"):
        return metric_report(request)
    bps = number(request.get("market_bps", 0), 0, 10000, "Сдвиг кривой, б.п.")
    if mode in ("demo", "alternative"):
        raw = alternative_demo(2412) if mode == "alternative" else demo_raw()
        dataset = validate(raw, "Синтетическое демо")
    elif mode == "calendar":
        dataset = mart_calendar()
    elif mode in ("postgres", "team-runs"):
        raw = normalize_runs(request["dataset"]["runs"]) if mode == "team-runs" else request["dataset"]
        snapshots = raw["manifest"]["valuation_dates"]
        if mode == "postgres" and len(snapshots) != 2:
            raise DataError("Нужны ровно два среза портфеля.")
        dates = [iso(row["as_of"], "Дата оценки") for row in snapshots]
        if len(set(dates)) != len(dates):
            raise DataError("У срезов должны быть разные даты оценки.")
        rows = query_mart(dates)
        available = {str(row[0]) for row in rows}
        if missing := sorted(str(day) for day in dates if str(day) not in available):
            raise DataError(f"В витрине команды 2 нет базовой кривой на {', '.join(missing)}.")
        dataset = with_mart_curves(raw, rows)
        if dataset.manifest.get("team_import"):
            check_audited_curves(raw, dataset)
    else:
        raise ValueError("Unsupported report mode")
    manifest = dataset.manifest
    provenance = {
        "dataset_id": manifest["dataset_id"],
        "dashboard_revision": DASHBOARD_REVISION,
        "synthetic": manifest["source"] == "synthetic" or manifest.get("team_synthetic", False),
        "curve_source": manifest.get("curve_source", "Синтетические кривые"),
        "curves": [{"date": str(day), "id": curve["curve_id"], "version": curve["curve_version"]}
                   for day, curve in sorted(dataset.curves.items())],
        "team_runs": manifest.get("team_runs", []),
    }
    shifted = parallel_shift(snapshot(dataset, max(dataset.dates)), bps)
    # Calendar exports can have 35 dates. Avoid materializing 1,225 comparisons on the web.
    payload, _ = dashboard_payload(dataset, all_pairs=mode != "calendar")
    comparisons = list(payload.pop("comparisons").values())
    comparison = next(row for row in comparisons if row["date_a"] == payload["default_a"]
                      and row["date_b"] == payload["default_b"])
    shifts = [{"date": day, "complete": scenario["coverage_complete"] and bool(scenario["portfolio"]),
               "values": [{"bps": level, "pv": values[0]}
                          for level, values in (scenario["portfolio"] or {}).get("values", {}).items()]}
              for day, scenario in payload["scenarios"].items()]
    return {**payload, "comparisons": comparisons, "comparison": comparison,
            "shifts": shifts, "parallel_shift": shifted, "provenance": provenance,
            "assistant_available": mode in ASSISTANT_MODES and bool(os.getenv("MAI_API_KEY", "").strip())}


class ReportHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def reply(self, status, result):
        payload = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"status": "ok"})
        return self.reply(404, {})

    def do_POST(self):
        if self.path not in ("/report", "/ask"):
            return self.reply(404, {})
        request = {}
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = MAX_ASSISTANT_REQUEST if self.path == "/ask" else MAX_REQUEST
            if not 0 < size <= limit:
                return self.reply(413, {"message": "Недопустимый размер запроса."})
            request = json.loads(self.rfile.read(size))
            if self.path == "/ask":
                output = assistant_answer(request)
            else:
                # A 35-date report keeps all date pairs in memory during rendering.
                with REPORT_LOCK:
                    output = report(request)
        except DataError as error:
            return self.reply(400, {"message": str(error)[:350]})
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            if self.path == "/ask":
                return self.reply(422, {"message": "Не удалось подтвердить ответ по фактам дашборда."})
            message = "Проверьте формат двух срезов и наличие кривых на обе даты."
            if isinstance(request, dict) and request.get("mode") in ("metric-demo", "metric-csv"):
                message = "Проверьте CSV и поля конфигурации анализа."
            return self.reply(400, {"message": message})
        except ServiceUnavailable as error:
            return self.reply(503, {"message": str(error) or "Витрина кривых временно недоступна."})
        except OSError as error:
            LOG.warning("Report source unavailable (%s)", type(error).__name__)
            return self.reply(502, {"message": "Внешний сервис временно недоступен."})
        except Exception as error:
            LOG.error("Report generation failed (%s)", type(error).__name__)
            return self.reply(500, {"message": "Не удалось построить отчёт."})
        return self.reply(200, output)


def create_server(port=8767):
    return ThreadingHTTPServer(("127.0.0.1", port), ReportHandler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    with create_server(parser.parse_args().port) as server:
        server.serve_forever()
