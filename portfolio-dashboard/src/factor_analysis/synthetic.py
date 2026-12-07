from dataclasses import asdict
from pathlib import Path
import json

import numpy as np
import pandas as pd

from .data import Config


def generate(directory, entities=180, seed=42):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    base_rate = rng.uniform(0.02, 0.18, entities)
    base_term = rng.uniform(0.5, 8, entities)
    base_amount = rng.uniform(80, 180, entities)
    categories = rng.choice(["fixed", "floating"], entities)
    rows = []
    for month in range(1, 7):
        rate = np.clip(base_rate + rng.normal(0, 0.016, entities) + month * 0.0005, 0.01, 0.22)
        term = np.clip(base_term + rng.normal(0, 0.4, entities) - month * 0.035, 0.1, 9)
        amount = base_amount + rng.normal(0, 4, entities)
        if month == 6:
            rate += 0.012
            amount += 6
        values = amount * np.exp(-rate * term) + np.where(categories == "floating", 8 * rate * term, 0)
        values += rng.normal(0, 0.1, entities)
        for i in range(entities):
            rows.append({"period": f"2026-{month:02d}-01", "entity_id": f"deal-{i:04d}",
                         "rate": rate[i], "term": term[i], "amount": amount[i],
                         "product": categories[i], "NPV": values[i]})
    frame = pd.DataFrame(rows)
    config = Config(target="NPV", target_definition="Синтетический target: amount*exp(-rate*term) "
                    "+ 8*rate*term для floating + шум. Это учебная функция, не банковская методика NPV.",
                    units="условных денежных единиц", row_definition="один синтетический объект на дату снимка",
                    before="2026-05-01", after="2026-06-01", aggregation="sum", data_kind="synthetic",
                    numeric=["rate", "term", "amount"], categorical=["product"], seed=seed,
                    labels={"rate": "Ставка", "term": "Срок", "amount": "Величина потока", "product": "Тип продукта"})
    data_path, config_path = directory / "snapshots.csv", directory / "config.json"
    frame.to_csv(data_path, index=False)
    config_path.write_text(json.dumps(asdict(config), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data_path, config_path
