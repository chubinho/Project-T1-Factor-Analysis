import math


def scenario_summary(npv_base, stress_npvs):
    if isinstance(npv_base, bool) or not isinstance(npv_base, (int, float)) or not math.isfinite(npv_base):
        raise ValueError("Базовая NPV должна быть конечным числом.")
    if not isinstance(stress_npvs, dict) or not stress_npvs:
        raise ValueError("Нужна непустая карта стрессовых NPV.")
    changes = {}
    for scenario, value in stress_npvs.items():
        if not isinstance(scenario, str) or not scenario.strip():
            raise ValueError("Сценарий должен иметь непустое название.")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Стрессовая NPV должна быть конечным числом.")
        difference = value - npv_base
        if not math.isfinite(difference):
            raise ValueError("Разность NPV вне конечного числового диапазона.")
        changes[scenario] = difference
    ec = min(changes.values())
    return {"npv_base": npv_base, "stress_npvs": dict(stress_npvs), "dnpv": changes,
            "ec_signed": ec, "worst_scenarios": sorted(s for s, value in changes.items() if value == ec),
            "definition": "dNPV = stress - base; EC_signed = min(dNPV)"}
