"""Normalize published Team 1 run data, preserving its source identifiers."""


from .data import DataError
from .portfolio_data import TEAM_CONVENTION, iso, number
from .team_snapshots import FLOW_TYPES, epoch_date, safe_id, uuid_id

MAX_DEALS = 300
MAX_PAYMENTS = 4_000
PAYMENT_TYPES = {1: "ANN", 2: "RGM", 3: "SIMPLE"}


def card_date(value, field):
    if type(value) is int:
        return epoch_date(value, field).isoformat()
    if isinstance(value, str) and value.endswith((" 00:00:00", "T00:00:00")):
        value = value[:10]
    return iso(value, field).isoformat()


def deal_from_card(card, as_of, deal_id):
    debt = number(card["current_principal_amt"], 0, 1e12, "Остаток основного долга")
    start = card_date(card["deal_dttm"], "Дата начала")
    maturity = card_date(card["maturity_dttm"], "Дата окончания")
    if start > as_of or maturity < start or card["currency_id"] != 643:
        raise DataError(f"{deal_id}: для анализа нужна сделка RUB с согласованными датами.")
    rate_type = card["rate_type_cd"]
    if rate_type not in (1, 2):
        raise DataError(f"{deal_id}: неизвестный тип ставки.")
    # The report does not say whether a floating input is all-in or a spread.
    rate = card.get("interest_rate") if rate_type == 1 else None
    if rate is not None:
        rate = number(rate, 0, 1, "Фиксированная ставка")
    return {
        "as_of": as_of, "deal_id": deal_id, "status": "active", "currency": "RUB",
        "outstanding": debt, "start_date": start, "maturity": maturity,
        "annual_rate": rate, "rate_type": "fixed" if rate_type == 1 else "floating",
        "payment_type": PAYMENT_TYPES.get(card["discriminator"], "external"),
        "product": str(card["product"]) if card.get("product") is not None else None,
    }


def normalize_run(run):
    run_id = uuid_id(run["run_id"], "Прогон команды 1")
    portfolio_id = safe_id(run["portfolio_id"], "Портфель команды 1")
    snapshot_id = safe_id(run["snapshot_id"], "Срез команды 1")
    as_of = iso(run["as_of"], "Дата прогона").isoformat()
    revision = safe_id(run["revision"], "Ревизия отчёта")
    cards, payments = run["cards"], run["payments"]
    count = run["deal_count"]
    if not (type(count) is int and len(cards) == count <= MAX_DEALS and len(payments) <= MAX_PAYMENTS):
        raise DataError("Не все сделки получены или превышен лимит веб-анализа.")
    deals, flows, future = {}, [], set()
    for key, card in cards.items():
        if card["deal_id"] != key:
            raise DataError(f"{key}: идентификатор карточки расходится с отчётом команды 1.")
        deals[key] = deal_from_card(card, as_of, key)
    for row in payments:
        deal_id, event = row["deal"], row["event"]
        if deal_id not in deals or row["currency"] != "643" or row["scenario"] != "base":
            raise DataError("Опубликованные потоки расходятся с карточками сделок или валютой прогона.")
        amount = float(row["amount"])
        if event in ("repricing", "subsidy_repricing") and amount == 0:
            continue
        if event not in FLOW_TYPES:
            raise DataError(f"{deal_id}: неподдерживаемый тип потока {event}.")
        due = iso(row["date"], "Дата выплаты").isoformat()
        sequence = row["sequence"]
        if type(sequence) is not int or sequence < 0:
            raise DataError(f"{deal_id}: не задана последовательность платежа.")
        if due > as_of:
            future.add(deal_id)
        flows.append({
            "deal_id": deal_id, "as_of": as_of, "currency": "RUB", "flow_id": str(sequence),
            "flow_type": FLOW_TYPES[event], "source_type": event, "payment_date": due,
            "amount": amount,
        })
    for key, deal in deals.items():
        if key not in future and deal["outstanding"] == 0 and deal["maturity"] <= as_of:
            deal["status"] = "closed"
    source = {"run_id": run_id, "snapshot_id": snapshot_id, "as_of": as_of, "revision": revision}
    return portfolio_id, source, deals, flows


def normalize_runs(runs):
    if not isinstance(runs, list) or not 1 <= len(runs) <= 9:
        raise DataError("Нужно от 1 до 9 завершённых прогонов одного портфеля.")
    ordered = sorted(map(normalize_run, runs), key=lambda row: row[1]["as_of"])
    portfolio = ordered[0][0]
    sources = [row[1] for row in ordered]
    if (any(row[0] != portfolio for row in ordered)
            or any(len({s[key] for s in sources}) != len(runs) for key in ("run_id", "snapshot_id", "as_of"))):
        raise DataError("Нужны разные срезы одного портфеля команды 1 с разными датами оценки.")
    starts = {}
    for _, source, deals, _ in ordered:
        for key, deal in deals.items():
            # Data Prep can default an unknown origination date to the snapshot date.
            start = deal["start_date"]
            if start != source["as_of"] and starts.setdefault(key, start) != start:
                raise DataError(f"{key}: по срезам различаются даты выдачи сделки.")
    manifest = {
        "dataset_id": portfolio, "source": "external", "schema_version": 1, "currency": "RUB",
        "convention": TEAM_CONVENTION,
        "valuation_dates": [{"as_of": source["as_of"], "complete": True} for source in sources],
        "team_runs": sources,
        "team_synthetic": any(source["snapshot_id"].startswith(("ui-", "happy-")) for source in sources),
    }
    return {"manifest": manifest, "deals": [deal for _, _, deals, _ in ordered for deal in deals.values()],
            "flows": [flow for _, _, _, flows in ordered for flow in flows]}
