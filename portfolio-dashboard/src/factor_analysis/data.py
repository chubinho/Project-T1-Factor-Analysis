import csv
import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd


class DataError(ValueError):
    pass


@dataclass
class Config:
    target: str
    target_definition: str
    units: str
    row_definition: str
    before: str
    after: str
    aggregation: str
    data_kind: str
    period: str = "period"
    entity: str = "entity_id"
    numeric: list[str] = field(default_factory=list)
    categorical: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    scope: str = "strict"
    seed: int = 42
    trees: int = 160
    permutations: int = 96
    stability_runs: int = 5
    min_history_rows: int = 80
    min_pairs: int = 20
    max_residual_ratio: float = 0.3
    max_stability_ratio: float = 0.5
    max_evaluation_cells: int = 2000000

    def validate(self):
        if not all(isinstance(v, str) and v.strip() for v in
                   [self.target, self.target_definition, self.units, self.row_definition,
                    self.before, self.after, self.period, self.entity]):
            raise DataError("Опишите target, единицы, строку и периоды явно.")
        if self.aggregation not in {"sum", "mean"}:
            raise DataError("aggregation должна быть sum или mean.")
        if self.data_kind not in {"synthetic", "real"}:
            raise DataError("data_kind должна быть synthetic или real.")
        if self.scope not in {"strict", "intersection"}:
            raise DataError("scope должна быть strict или intersection.")
        if type(self.seed) is not int or not 0 <= self.seed < 2 ** 32:
            raise DataError("seed должна быть целым числом от 0 до 2^32-1.")
        for name in ["numeric", "categorical", "exclude"]:
            value = getattr(self, name)
            if not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value):
                raise DataError(f"{name} должна быть списком названий колонок.")
        if not isinstance(self.labels, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                                  for k, v in self.labels.items()):
            raise DataError("labels должна сопоставлять строковые названия и подписи.")
        if len({self.target, self.period, self.entity}) != 3:
            raise DataError("Колонки target, period и entity должны различаться.")
        if set(self.numeric) & set(self.categorical):
            raise DataError("Типы факторов пересекаются.")
        for name in ["trees", "permutations", "stability_runs", "min_history_rows",
                     "min_pairs", "max_evaluation_cells"]:
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise DataError(f"{name} должна быть положительным целым числом.")
        if self.stability_runs < 3 or self.min_pairs < 2 or self.min_history_rows < 4:
            raise DataError("Нужно минимум 3 проверки устойчивости, 2 пары и 4 строки истории.")
        for name in ["max_residual_ratio", "max_stability_ratio"]:
            if not np.isfinite(getattr(self, name)) or getattr(self, name) <= 0:
                raise DataError(f"{name} должна быть конечной положительной величиной.")

    @classmethod
    def load(cls, path):
        try:
            result = cls(**json.loads(Path(path).read_text(encoding="utf-8")))
            result.validate()
            return result
        except (TypeError, json.JSONDecodeError) as exc:
            raise DataError(f"Некорректная конфигурация: {exc}") from exc


def profile(frame):
    columns = {}
    for name in frame:
        s = frame[name]
        item = {"dtype": str(s.dtype), "missing": int(s.isna().sum()),
                "unique": int(s.nunique())}
        if pd.api.types.is_numeric_dtype(s):
            finite = s[np.isfinite(s)]
            item["nonfinite"] = int((s.notna() & ~np.isfinite(s)).sum())
            if len(finite):
                q1, q3 = finite.quantile([0.25, 0.75])
                item.update(min=float(finite.min()), max=float(finite.max()),
                            median=float(finite.median()),
                            iqr_outliers=int(((finite < q1 - 1.5 * (q3 - q1)) |
                                              (finite > q3 + 1.5 * (q3 - q1))).sum()))
        columns[name] = item
    return {"rows": len(frame), "columns": columns}


def prepare(frame, config):
    config.validate()
    frame = frame.copy()
    required = [config.target, config.period, config.entity]
    missing = set(required + config.numeric + config.categorical + config.exclude) - set(frame)
    if missing:
        raise DataError(f"Отсутствуют колонки: {sorted(missing)}")
    if frame[required].isna().any().any():
        raise DataError("target, period и entity не могут содержать пропуски.")
    frame[config.period] = frame[config.period].astype(str)
    frame[config.entity] = frame[config.entity].astype(str)
    if (frame[config.entity].str.strip() == "").any():
        raise DataError("Пустой идентификатор объекта.")
    if frame.duplicated([config.period, config.entity]).any():
        raise DataError("Найдены дубликаты пары период–объект.")
    try:
        dates = pd.to_datetime(frame[config.period], format="ISO8601", errors="raise", utc=True)
        before = pd.to_datetime(config.before, format="ISO8601", utc=True)
        after = pd.to_datetime(config.after, format="ISO8601", utc=True)
    except ValueError as exc:
        raise DataError("Периоды должны быть ISO датами, например 2026-09-01.") from exc
    if before >= after:
        raise DataError("before должен предшествовать after.")
    if frame.assign(_date=dates).duplicated(["_date", config.entity]).any():
        raise DataError("Разные записи даты обозначают один период–объект.")
    reserved = set(required + config.exclude)
    factors = config.numeric + config.categorical
    if len(set(factors)) != len(factors) or reserved & set(factors):
        raise DataError("Факторы должны быть уникальными и не включать служебные колонки.")
    if not factors:
        factors = [c for c in frame if c not in reserved]
        numeric = [c for c in factors if pd.api.types.is_numeric_dtype(frame[c])]
        categorical = [c for c in factors if c not in numeric]
    else:
        numeric, categorical = config.numeric, config.categorical
    if not factors or len(factors) > 20:
        raise DataError("Прототип поддерживает от 1 до 20 факторов; сгруппируйте признаки явно.")
    for name in [config.target] + numeric:
        try:
            frame[name] = pd.to_numeric(frame[name], errors="raise").astype(float)
        except (ValueError, TypeError) as exc:
            raise DataError(f"{name}: ожидаются числа.") from exc
        if np.isinf(frame[name]).any():
            raise DataError(f"{name}: бесконечные значения недопустимы.")
    for name in categorical:
        frame[name] = frame[name].map(lambda v: "<missing>" if pd.isna(v) else str(v))
    if not np.isfinite(frame[config.target]).all():
        raise DataError("target должен содержать только конечные значения.")
    baseline = frame.loc[dates == before].set_index(config.entity)
    current = frame.loc[dates == after].set_index(config.entity)
    if baseline.empty or current.empty:
        raise DataError("Нет данных одного из сравниваемых периодов.")
    entered = sorted(set(current.index) - set(baseline.index))
    exited = sorted(set(baseline.index) - set(current.index))
    if (entered or exited) and config.scope == "strict":
        raise DataError("Изменился состав объектов. Согласуйте правило; intersection сравнит только общие объекты.")
    common = sorted(set(baseline.index) & set(current.index))
    if len(common) < config.min_pairs:
        raise DataError(f"Недостаточно пар: {len(common)}; настроенный минимум {config.min_pairs}.")
    history = frame.loc[dates < before].copy()
    historical_dates = sorted(pd.to_datetime(history[config.period], format="ISO8601", utc=True).unique())
    if len(historical_dates) < 2 or len(history) < config.min_history_rows:
        raise DataError("Нужно два периода истории до before и достаточное число строк истории.")
    for name in numeric:
        if history[name].isna().all():
            raise DataError(f"{name}: вся история содержит пропуски.")
    scope = {"matched": len(common), "entered": entered, "exited": exited,
             "baseline_count": len(baseline), "current_count": len(current),
             "rule": config.scope}
    return frame, history, baseline.loc[common], current.loc[common], factors, numeric, categorical, scope


def load_csv(path, config):
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = next(csv.reader(stream), [])
    if len(header) != len(set(header)):
        raise DataError("Повторяющиеся названия колонок CSV.")
    frame = pd.read_csv(path, dtype={config.entity: str, config.period: str})
    return frame, {"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                   "config": asdict(config)}
