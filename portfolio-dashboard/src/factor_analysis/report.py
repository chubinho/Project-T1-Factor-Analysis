import html
import json
from pathlib import Path

from .explanation import FLAGS, SHAPES, fact_catalog
from .integrity import verify_report


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def save_report(report, explanation, directory):
    verify_report(report)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "report.json", report)
    write_json(directory / "explanation.json", explanation)
    (directory / "explanation.md").write_text(explanation["text"] + "\n", encoding="utf-8")
    template = (Path(__file__).with_name("report_template.html")).read_text(encoding="utf-8")
    payload = json.dumps({"report": report, "facts": fact_catalog(report), "explanation": explanation,
                          "translations": {"flags": FLAGS, "shapes": SHAPES}},
                         ensure_ascii=False, allow_nan=False).replace("<", "\\u003c").replace("&", "\\u0026")
    rendered = template.replace("__TITLE__", html.escape(report["config"]["target"])).replace("__PAYLOAD__", payload, 1)
    (directory / "report.html").write_text(rendered, encoding="utf-8")
    return directory / "report.html"
