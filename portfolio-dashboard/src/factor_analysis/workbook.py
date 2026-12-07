import csv
import hashlib
import posixpath
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from xml.etree import ElementTree as ET

from .data import DataError


NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def read_workbook(path):
    path = Path(path)
    result = {}
    try:
        with zipfile.ZipFile(path) as archive:
            if sum(info.file_size for info in archive.infolist()) > 50000000:
                raise DataError("Книга превышает лимит распакованного размера 50 MB.")
            strings = []
            if "xl/sharedStrings.xml" in archive.namelist():
                strings = ["".join(si.itertext()) for si in ET.fromstring(archive.read("xl/sharedStrings.xml"))]
            root = ET.fromstring(archive.read("xl/workbook.xml"))
            props = root.find("m:workbookPr", NS)
            if props is not None and props.get("date1904") in {"1", "true"}:
                raise DataError("Импорт графика ожидает систему дат Excel 1900.")
            rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
            targets = {item.get("Id"): item.get("Target") for item in rels}
            for sheet in root.findall("m:sheets/m:sheet", NS):
                rid = sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                target = targets[rid]
                name = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
                cells = {}
                for cell in ET.fromstring(archive.read(name)).findall(".//m:sheetData/m:row/m:c", NS):
                    value, formula = cell.find("m:v", NS), cell.find("m:f", NS)
                    content = value.text if value is not None else None
                    kind = cell.get("t")
                    if kind == "s" and content is not None:
                        content = strings[int(content)]
                    elif kind == "inlineStr":
                        inline = cell.find("m:is", NS)
                        content = "".join(inline.itertext()) if inline is not None else None
                    elif kind not in {"str", "e", "b"} and content is not None:
                        content = float(content)
                    cells[cell.get("r")] = {"value": content, "formula": formula.text if formula is not None else None,
                                            "error": kind == "e"}
                result[sheet.get("name")] = cells
    except (zipfile.BadZipFile, KeyError, ET.ParseError, IndexError, ValueError) as exc:
        raise DataError(f"Не удалось прочитать книгу: {exc}") from exc
    return result


def excel_date(number):
    if not isinstance(number, (int, float)) or number < 61 or number != int(number):
        raise DataError("Ожидается целая дата Excel после 1900-03-01.")
    try:
        return (datetime(1899, 12, 30) + timedelta(days=number)).date().isoformat()
    except (OverflowError, ValueError) as exc:
        raise DataError("Дата Excel вне допустимого диапазона.") from exc


def round_money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def inspect_annuity(path):
    sheets = read_workbook(path)
    if not {"График платежей", "Расчет платежа"} <= set(sheets):
        raise DataError("Не найдены листы ожидаемого аннуитетного образца.")
    cells = sheets["График платежей"]
    def get(address):
        cell = cells.get(address, {})
        if cell.get("error") or cell.get("value") is None:
            raise DataError(f"Нет корректного сохранённого значения {address}; пересчитайте файл в Excel.")
        return cell["value"]
    for address, expected in {"B8": "Дата", "C8": "Платеж", "D8": "Проценты",
                              "E8": "Тело кредита", "F8": "Остаток"}.items():
        if get(address) != expected:
            raise DataError(f"Изменён контракт графика: {address}.")
    parameters = {"opening_date": excel_date(get("I9")), "balance_date": excel_date(get("I10")),
                  "principal": get("I11"), "annual_contract_rate": get("I12"),
                  "frequency_months": get("I13"), "last_payment_date": excel_date(get("I14")),
                  "first_payment_date": excel_date(get("I15")), "payments_count": get("I16"),
                  "period_contract_rate": get("I17"), "regular_payment": get("I18"),
                  "interest_method": get("I19"), "days_per_year": get("I20")}
    count = parameters["payments_count"]
    if not isinstance(count, float) or count != int(count) or not 1 <= count <= 600:
        raise DataError("Количество платежей не соответствует образцу 1–600.")
    count = int(count)
    if parameters["days_per_year"] <= 0 or parameters["interest_method"] not in {"Факт / 365", "Ставка / 12"}:
        raise DataError("Способ начисления не поддержан проверкой образца.")
    rows, checks = [], []
    previous_date = datetime.fromisoformat(parameters["balance_date"]).date()
    previous_balance = round_money(parameters["principal"])
    coefficient, coefficient_sum = 1.0, 0.0
    calculation = sheets["Расчет платежа"]
    def check(name, passed, cell):
        checks.append({"check": name, "passed": bool(passed), "source": cell})
    for i in range(count):
        row = i + 10
        date = excel_date(get(f"B{row}"))
        payment, interest, principal, balance = [round_money(get(f"{column}{row}")) for column in "CDEF"]
        payment_date = datetime.fromisoformat(date).date()
        days = (payment_date - previous_date).days
        period_rate = (parameters["annual_contract_rate"] * days / parameters["days_per_year"]
                       if parameters["interest_method"] == "Факт / 365" else parameters["period_contract_rate"])
        expected_interest = round_money(float(previous_balance) * period_rate)
        coefficient /= 1 + period_rate
        coefficient_sum += coefficient
        check("chronological_date", days > 0, f"B{row}")
        check("payment_split", payment == interest + principal, f"C{row}:E{row}")
        check("principal_rollforward", balance == previous_balance - principal, f"E{row}:F{row}")
        check("interest_formula", abs(interest - expected_interest) <= Decimal("0.01"), f"D{row}")
        cached_coefficient = calculation.get(f"F{row}", {}).get("value")
        check("coefficient_recurrence", isinstance(cached_coefficient, (float, int)) and
              abs(cached_coefficient - coefficient) < 1e-10, f"Расчет платежа!F{row}")
        rows.append({"payment_date": date, "payment": float(payment), "interest": float(interest),
                     "principal": float(principal), "closing_balance": float(balance),
                     "source_row": row})
        previous_date, previous_balance = payment_date, balance
    check("principal_total", abs(sum(Decimal(str(r["principal"])) for r in rows) -
                                  round_money(parameters["principal"])) <= Decimal("0.01"), "E10:E609")
    check("final_balance", previous_balance == 0, f"F{count + 9}")
    check("first_date", rows[0]["payment_date"] == parameters["first_payment_date"], "B10,I15")
    check("last_date", rows[-1]["payment_date"] == parameters["last_payment_date"], f"B{count + 9},I14")
    for key, column, summary in [("payment", "C", "B5"), ("interest", "D", "D5")]:
        check(f"{key}_total", abs(sum(r[key] for r in rows) - get(summary)) < 0.01, f"{column}10:{column}609,{summary}")
    if parameters["interest_method"] == "Факт / 365":
        check("annuity_formula", round_money(parameters["principal"] / coefficient_sum) ==
              round_money(parameters["regular_payment"]), "I18,Расчет платежа!F5")
    assumptions = [{"cell": address, "text": cell["value"]} for address, cell in cells.items()
                   if address.startswith("H") and address[1:].isdigit() and int(address[1:]) >= 24 and cell["value"]]
    return {"source": {"path": str(Path(path).resolve()),
                       "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()},
            "classification": "single_contract_future_cashflow_schedule",
            "parameters": parameters, "cashflows": rows, "checks": checks,
            "checks_passed": all(item["passed"] for item in checks),
            "source_assumptions": assumptions,
            "limitations": ["Проверены сохранённые значения и выбранные формулы независимо; Excel не запускался.",
                            "Книга содержит один график, а не исторические снимки NPV.",
                            "Ставка договора не устанавливает ставку рыночного дисконтирования.",
                            "Определение NPV, сценарии и история факторов не заданы этим графиком."]}


def export_cashflows(result, path):
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(result["cashflows"][0]))
        writer.writeheader()
        writer.writerows(result["cashflows"])
