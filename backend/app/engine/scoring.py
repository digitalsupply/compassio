from typing import Any


def _round(value: float) -> float:
    return round(value, 2)


# MHT 单分量表三级分级（沿用原量表约定：≤3 无明显倾向 / 4-7 一定困扰 / ≥8 明显倾向）。
# 该分级为确定性事实，供报告展示与 LLM 措辞锚定，LLM 不得改判。
_MHT_SUBSCALE_LEVEL_LABELS = {
    "normal": "无明显倾向",
    "mild": "存在一定程度的困扰",
    "high": "存在明显的心理问题倾向",
}


def _mht_subscale_level(total: int, low: int | None, high: int | None) -> str:
    if high is not None and total >= high:
        return "high"
    if low is not None and total <= low:
        return "normal"
    return "mild"


def score_mht(scale: dict, answers: dict[int, int]) -> dict[str, Any]:
    items = {i["id"]: i for i in scale["items"]}
    validity_ids = set(scale["validity_scale"]["item_ids"])
    subscales = scale["subscales"]

    subscale_scores = {}
    subscale_concerns = {}
    for sub in subscales:
        total = sum(answers.get(iid, 0) for iid in sub["item_ids"])
        level = _mht_subscale_level(total, sub.get("low_cutoff"), sub.get("high_cutoff"))
        subscale_scores[sub["key"]] = {
            "name": sub["name"],
            "score": total,
            "item_count": len(sub["item_ids"]),
            "high_cutoff": sub.get("high_cutoff"),
            "low_cutoff": sub.get("low_cutoff"),
            "level": level,
            "level_label": _MHT_SUBSCALE_LEVEL_LABELS[level],
        }
        if sub.get("high_cutoff") is not None and total >= sub["high_cutoff"]:
            subscale_concerns[sub["key"]] = {
                "name": sub["name"],
                "score": total,
                "cutoff": sub["high_cutoff"],
            }

    validity_score = sum(answers.get(iid, 0) for iid in validity_ids)
    is_valid = validity_score < scale["validity_scale"]["invalid_cutoff"]

    non_validity_items = [iid for iid in items if iid not in validity_ids]
    total_score = sum(answers.get(iid, 0) for iid in non_validity_items)

    total_level = "high"
    total_label = "心理状况较差，焦虑程度较高，需重点关注与特别指导"
    bands = scale["total_score"]["bands"]
    if total_score <= bands[0]["max"]:
        total_level = "normal"
        total_label = bands[0]["label"]
    elif total_score <= bands[1]["max"]:
        total_level = "subthreshold"
        total_label = bands[1]["label"]

    return {
        "scale_id": scale["id"],
        "validity_score": validity_score,
        "is_valid": is_valid,
        "invalid_cutoff": scale["validity_scale"]["invalid_cutoff"],
        "total_score": total_score,
        "total_level": total_level,
        "total_label": total_label,
        "subscales": subscale_scores,
        "subscale_concerns": subscale_concerns,
    }


def score_mssmhs(scale: dict, answers: dict[int, int]) -> dict[str, Any]:
    subscales = scale["subscales"]
    factor_scores = {}
    factor_bands = {}
    total_sum = 0
    total_count = len(scale["items"])

    bands = scale["scoring"]["bands"]
    for sub in subscales:
        s = sum(answers.get(iid, 0) for iid in sub["item_ids"])
        mean = _round(s / len(sub["item_ids"]))
        total_sum += s
        factor_scores[sub["key"]] = {
            "name": sub["name"],
            "sum": s,
            "mean": mean,
            "item_count": len(sub["item_ids"]),
        }
        if mean < bands[0]["max"]:
            level = "normal"
            label = bands[0]["label"]
        elif mean < bands[1]["max"]:
            level = "mild"
            label = bands[1]["label"]
        else:
            level = "moderate_plus"
            label = bands[2]["label"]
        factor_bands[sub["key"]] = {"level": level, "label": label}

    total_mean = _round(total_sum / total_count)
    overall_level = "normal" if total_mean < 2 else "overall_issue"

    return {
        "scale_id": scale["id"],
        "total_sum": total_sum,
        "total_mean": total_mean,
        "overall_level": overall_level,
        "factors": factor_scores,
        "factor_bands": factor_bands,
    }


def score_teacher_ref(scale: dict, answers: dict[int, int]) -> dict[str, Any]:
    items = {i["id"]: i for i in scale["items"]}
    subscales = scale["subscales"]
    scoring = scale["scoring"]

    def raw_value(iid: int) -> int:
        raw = answers.get(iid, 1)
        if items[iid].get("reverse"):
            return 7 - raw
        return raw

    factor_scores = {}
    factor_bands = {}
    total_sum = 0
    for sub in subscales:
        vals = [raw_value(iid) for iid in sub["item_ids"]]
        s = sum(vals)
        mean = _round(s / len(sub["item_ids"]))
        total_sum += s
        factor_scores[sub["key"]] = {
            "name": sub["name"],
            "sum": s,
            "mean": mean,
            "item_count": len(sub["item_ids"]),
        }
        band = scoring["bands"][-1]
        for b in scoring["bands"]:
            if b.get("min") is not None and mean >= b["min"]:
                band = b
                break
        factor_bands[sub["key"]] = {"level": band["level"], "label": band["label"]}

    total_mean = _round(total_sum / len(scale["items"]))
    total_band = scoring["total_bands"][-1]
    for b in scoring["total_bands"]:
        if b.get("min") is not None and total_mean >= b["min"]:
            total_band = b
            break

    return {
        "scale_id": scale["id"],
        "direction": scoring.get("direction", "score_high_is_healthy"),
        "total_sum": total_sum,
        "total_mean": total_mean,
        "total_level": total_band["level"],
        "total_label": total_band["label"],
        "factors": factor_scores,
        "factor_bands": factor_bands,
    }


def _option_bounds(scale: dict) -> tuple[int, int]:
    values = [o["value"] for o in scale.get("options", [])]
    if not values:
        return 0, 0
    return min(values), max(values)


def _band_for(value: float, bands: list[dict], direction: str) -> dict | None:
    """Pick a band.

    ``score_high_is_worse`` bands declare an exclusive upper bound (``max``) and
    are evaluated ascending; ``score_high_is_healthy`` bands declare a lower
    bound (``min``) and are evaluated in declaration order. The final band may
    omit its bound and acts as the open-ended remainder.
    """
    if not bands:
        return None
    if direction == "score_high_is_healthy":
        for band in bands:
            if band.get("min") is not None and value >= band["min"]:
                return band
        return bands[-1]
    for band in bands:
        if band.get("max") is not None and value <= band["max"]:
            return band
    return bands[-1]


def _generic_factor_value(
    item: dict, raw: int | None, lo: int, hi: int
) -> int:
    """Return the scored value for one item.

    Unanswered items contribute the scale minimum (never a reverse-inflated
    maximum), which keeps in-progress scores monotone instead of overstating
    distress for the items a student has not reached yet.
    """
    if raw is None:
        return lo
    if item.get("reverse"):
        return (lo + hi) - raw
    return raw


def score_generic(scale: dict, answers: dict[int, int]) -> dict[str, Any]:
    """JSON-driven scorer for instruments that fit the banded-sum/mean model.

    Used by PHQ-9, GAD-7, DASS-21 and SDQ (and any future scale declaring
    ``scoring.method = "generic"``). Emits the same ``factors`` shape the
    report and class statistics already understand, plus factor scores with an
    optional multiplier (DASS-21 standard score = raw × 2).
    """
    config = scale.get("scoring", {}) or {}
    items = {i["id"]: i for i in scale["items"]}
    lo, hi = _option_bounds(scale)
    direction = config.get("direction", "score_high_is_worse")
    factors_cfg = config.get("factors") or {}

    factors: dict[str, dict[str, Any]] = {}
    factor_bands: dict[str, dict[str, str]] = {}

    for sub in scale["subscales"]:
        key = sub["key"]
        cfg = factors_cfg.get(key) or {}
        values = [
            _generic_factor_value(items[iid], answers.get(iid), lo, hi)
            for iid in sub["item_ids"]
        ]
        total = sum(values)
        count = len(values) or 1
        multiplier = float(cfg.get("multiplier", 1))
        score = _round(total * multiplier)
        factors[key] = {
            "name": sub["name"],
            "sum": total,
            "mean": _round(total / count),
            "score": score,
            "item_count": len(values),
        }
        band = _band_for(score, cfg.get("bands") or [], cfg.get("direction", direction))
        if band is not None:
            factor_bands[key] = {"level": band["level"], "label": band["label"]}

    total_cfg = config.get("total") or {}
    total_keys = total_cfg.get("subscales") or [s["key"] for s in scale["subscales"]]
    key_set = set(total_keys)
    total_ids = [
        iid for sub in scale["subscales"] if sub["key"] in key_set for iid in sub["item_ids"]
    ]
    total_sum = sum(
        _generic_factor_value(items[iid], answers.get(iid), lo, hi) for iid in total_ids
    )
    total_count = len(total_ids) or 1
    total_mean = _round(total_sum / total_count)
    aggregate = config.get("aggregate", "mean")

    result: dict[str, Any] = {
        "scale_id": scale["id"],
        "direction": direction,
        "aggregate": aggregate,
        "total_sum": total_sum,
        "total_mean": total_mean,
        "factors": factors,
        "factor_bands": factor_bands,
    }
    if aggregate == "sum":
        result["total_score"] = total_sum
    if total_cfg.get("bands"):
        basis = total_sum if aggregate == "sum" else total_mean
        band = _band_for(basis, total_cfg["bands"], total_cfg.get("direction", direction))
        if band is not None:
            result["total_level"] = band["level"]
            result["total_label"] = band["label"]
    return result


def score_assessment(scale: dict, answers: dict[int, int]) -> dict[str, Any]:
    scale_id = scale["id"]
    if scale_id == "mht":
        return score_mht(scale, answers)
    if scale_id == "mssmhs":
        return score_mssmhs(scale, answers)
    if scale_id == "teacher_ref":
        return score_teacher_ref(scale, answers)
    if (scale.get("scoring") or {}).get("method") == "generic":
        return score_generic(scale, answers)
    raise ValueError(f"Unsupported scale: {scale_id}")
