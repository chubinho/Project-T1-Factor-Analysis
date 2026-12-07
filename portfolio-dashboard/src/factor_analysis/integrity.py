import hashlib
import json


def verify_report(report):
    content = {k: v for k, v in report.items() if k != "analysis_id"}
    digest = hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()
    if digest != report.get("analysis_id"):
        raise ValueError("Отчёт изменён или повреждён: контрольная сумма не совпадает.")
    comparison = report["comparison"]
    balance = comparison["change"] - sum(f["contribution"] for f in report["factors"]) - comparison["residual"]
    if abs(balance) > 1e-7 * max(1, abs(comparison["change"])):
        raise ValueError("Нарушен баланс аналитического отчёта.")
