"""Additional portfolio metrics computed from validated snapshots."""
from collections import defaultdict
from datetime import date
from math import fsum

from .portfolio import dated_cashflows, discounted, snapshot
from .portfolio_data import check


def profile(deals, day):
    if any(deal.get("outstanding") is None for deal in deals):
        return dict(count=len(deals), outstanding=None, weighted_rate=None, weighted_years=None)
    debt = fsum(deal["outstanding"] for deal in deals)
    weighted = [deal for deal in deals if deal["outstanding"] > 0]
    as_of = date.fromisoformat(day)
    return {
        "count": len(deals),
        "outstanding": debt,
        "weighted_rate": (
            fsum(deal["annual_rate"] * deal["outstanding"] for deal in weighted) / debt
            if debt and all(deal.get("annual_rate") is not None for deal in weighted) else None
        ),
        "weighted_years": (
            fsum(max(0, (date.fromisoformat(deal["maturity"]) - as_of).days)
                 * deal["outstanding"] / 365 for deal in weighted) / debt
            if debt and all(deal.get("maturity") is not None for deal in weighted) else None
        ),
    }


def composition(a, b, details, attribution_order):
    sides = [profile([deal for deal in side["deals"].values() if deal["status"] == "active"],
                     side["date"]) for side in (a, b)]
    early, late = (a, b) if a["date"] <= b["date"] else (b, a)
    new = []
    groups = defaultdict(list)
    for row in details:
        deal_id = row["deal_id"]
        if row["status"] not in ("new", "exited"):
            continue
        if deal_id in early["deals"]:
            continue
        deal = late["deals"][deal_id]
        item = {"deal_id": deal_id, "payment_type": deal.get("payment_type", "—"),
                "rate_type": deal.get("rate_type", "—"), "annual_rate": deal.get("annual_rate"),
                "product": deal.get("product") or "—",
                "maturity": deal.get("maturity"), "outstanding": deal.get("outstanding"),
                "contribution": row["contribution"]}
        new.append(item)
        groups[item["product"], item["payment_type"], item["rate_type"]].append(item)
    unconfirmed = sum(
        row["status"] == "excluded"
        and early["deals"].get(row["deal_id"], {}).get("status") == "active"
        and (row["deal_id"] not in late["deals"]
             or late["deals"][row["deal_id"]].get("outstanding") == 0)
        for row in details
    )
    return {
        "a": sides[0], "b": sides[1],
        "delta": {key: sides[1][key] - sides[0][key]
                  if all(side[key] is not None for side in sides) else None
                  for key in ("outstanding", "weighted_rate", "weighted_years")},
        "complete": a["complete"] and b["complete"],
        "new_deals": new,
        "new_deals_date": late["date"],
        "new_groups": [
            {"product": product, "payment_type": kind, "rate_type": rate_type,
             **profile(items, late["date"]),
             "contribution": fsum(item["contribution"] for item in items)}
            for (product, kind, rate_type), items in sorted(groups.items())
        ],
        "repayment": {
            **repayment_breakdown(details, attribution_order[0] == a["date"]),
            "unconfirmed_closures": unconfirmed,
        },
    }


def repayment_breakdown(details, forward):
    result = {"scheduled_principal_pv": 0.0, "prepayment_pv": 0.0,
              "other_expired_pv": 0.0, "closure_pv": 0.0, "prepayment_observed": False}
    for row in details:
        for key in ("scheduled_principal_pv", "prepayment_pv", "other_expired_pv"):
            result[key] += row.get("repayment_pv", {}).get(key, 0)
        if row.get("repayment_pv", {}).get("prepayment_observed"):
            result["prepayment_observed"] = True
        if row["status"] == ("exited" if forward else "new"):
            result["closure_pv"] += row["contribution"]
    return result


def repayment_pv(before, start, end, curve):
    result = {"scheduled_principal_pv": 0.0, "prepayment_pv": 0.0,
              "other_expired_pv": 0.0, "prepayment_observed": False}
    for flow in before["flows"]:
        if not start.isoformat() < flow["payment_date"] <= end.isoformat():
            continue
        if flow["flow_type"] == "prepayment":
            key = "prepayment_pv"
            if flow["amount"] != 0:
                result["prepayment_observed"] = True
        elif flow["flow_type"] == "principal" and flow.get("source_type") != "close":
            key = "scheduled_principal_pv"
        else:
            key = "other_expired_pv"
        result[key] -= discounted(dated_cashflows([flow], start), curve)
    return result


def parallel_shift(snap, market_bps):
    """Value the eligible portfolio under a parallel upward rate shift."""
    check(type(market_bps) in (float, int) and 0 <= market_bps <= 10000,
          "market_bps", "ожидается сдвиг от 0 до 10000 б.п.")
    deals = [deal for deal in snap["deals"].values() if deal["status"] == "active" and deal["pv"] is not None]
    day = date.fromisoformat(snap["date"])
    base = fsum(deal["pv"] for deal in deals)
    stressed = fsum(discounted(dated_cashflows(deal["flows"], day), snap["curve"], market_bps)
                    for deal in deals)
    return {"date": snap["date"], "market_bps": market_bps, "pv_base": base if deals else None,
            "pv_stress": stressed if deals else None, "delta": stressed - base if deals else None,
            "count": len(deals), "complete": snap["complete"] and all(
                deal["status"] != "active" or (deal["pv"] is not None and not deal["warning"])
                for deal in snap["deals"].values())}


def analyze(dataset, date_a, date_b, market_bps=0):
    """Run the same comparison and scenario for an API caller."""
    from .portfolio import compare

    a, b = [snapshot(dataset, day) for day in (date_a, date_b)]
    return {"comparison": compare(a, b), "parallel_shift": parallel_shift(b, market_bps)}
