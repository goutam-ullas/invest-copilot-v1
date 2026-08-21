"""Pure helpers for the bounded V13 Hugging Face research programs."""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from datetime import date, datetime
from typing import Any, Iterable, Sequence


TOKEN_RE = re.compile(r"[a-z0-9]+")
NUMBER_RE = re.compile(r"[-+]?\(?\$?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\)?\s*(%|million|billion|thousand|m|bn|b)?", re.I)
UNIT_SCALE = {"%": 0.01, "thousand": 1e3, "m": 1e6, "million": 1e6,
              "b": 1e9, "bn": 1e9, "billion": 1e9}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_repo_record(raw: dict[str, Any], *, kind: str) -> dict[str, Any]:
    repo_id = str(raw.get("id") or "")
    revision = str(raw.get("sha") or "")
    if kind not in {"model", "dataset", "space"}:
        raise ValueError("kind must be model, dataset, or space")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo_id):
        raise ValueError("invalid repository id")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("repository is not bound to a commit SHA")
    card = raw.get("cardData") or {}
    siblings = sorted(str(item.get("rfilename")) for item in raw.get("siblings", []))
    return {
        "kind": kind,
        "repo_id": repo_id,
        "revision": revision,
        "last_modified": raw.get("lastModified"),
        "license": card.get("license"),
        "private": bool(raw.get("private")),
        "gated": raw.get("gated", False),
        "files": siblings,
        "safe_weight_files": [p for p in siblings if p.endswith(".safetensors")],
        "executable_files": [p for p in siblings if p.endswith((".py", ".bin", ".ckpt"))],
    }


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(str(text).lower())


def bm25_rank(query: str, documents: Sequence[str], *, k1: float = 1.5, b: float = 0.75) -> list[int]:
    if not documents:
        return []
    tokenized = [tokenize(doc) for doc in documents]
    q_terms = set(tokenize(query))
    avg_len = sum(map(len, tokenized)) / len(tokenized) or 1.0
    df = Counter(term for terms in tokenized for term in set(terms))
    scored: list[tuple[float, int]] = []
    for idx, terms in enumerate(tokenized):
        tf = Counter(terms)
        score = 0.0
        for term in q_terms:
            freq = tf.get(term, 0)
            if not freq:
                continue
            idf = math.log(1.0 + (len(documents) - df[term] + 0.5) / (df[term] + 0.5))
            denom = freq + k1 * (1.0 - b + b * len(terms) / avg_len)
            score += idf * freq * (k1 + 1.0) / denom
        scored.append((score, idx))
    return [idx for _, idx in sorted(scored, key=lambda item: (-item[0], item[1]))]


def retrieval_metrics(rankings: Sequence[Sequence[int]], expected: Sequence[int], ks: Iterable[int] = (1, 5, 10)) -> dict[str, Any]:
    if len(rankings) != len(expected):
        raise ValueError("rankings and expected lengths differ")
    if not expected:
        raise ValueError("empty evaluation")
    recalls = {int(k): 0 for k in ks}
    reciprocal = []
    for ranked, target in zip(rankings, expected):
        for k in recalls:
            recalls[k] += int(target in ranked[:k])
        reciprocal.append(1.0 / (ranked.index(target) + 1) if target in ranked else 0.0)
    return {
        "n": len(expected),
        "mrr": sum(reciprocal) / len(reciprocal),
        **{f"recall_at_{k}": recalls[k] / len(expected) for k in sorted(recalls)},
    }


def parse_financial_number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    text = str(value or "").strip().lower()
    match = NUMBER_RE.search(text)
    if not match:
        return None
    number = float(match.group(1).replace(",", ""))
    if "(" in match.group(0) and ")" in match.group(0):
        number *= -1.0
    suffix = (match.group(2) or "").lower()
    scale = UNIT_SCALE.get(suffix, 1.0)
    return number * scale


def financial_numbers(value: Any) -> list[float]:
    text = str(value or "").lower()
    values = []
    for match in NUMBER_RE.finditer(text):
        number = float(match.group(1).replace(",", ""))
        if "(" in match.group(0) and ")" in match.group(0):
            number *= -1.0
        suffix = (match.group(2) or "").lower()
        scale = UNIT_SCALE.get(suffix, 1.0)
        values.append(number * scale)
    return values


def financial_quantities(value: Any) -> list[dict[str, Any]]:
    out = []
    for match in NUMBER_RE.finditer(str(value or "").lower()):
        raw = float(match.group(1).replace(",", ""))
        if "(" in match.group(0) and ")" in match.group(0):
            raw *= -1.0
        suffix = (match.group(2) or "").lower()
        out.append({"raw": raw, "suffix": suffix or None, "scaled": raw * UNIT_SCALE.get(suffix, 1.0)})
    return out


def infer_unit_hint(text: Any) -> str | None:
    value = str(text or "").lower()
    if "%" in value or "percent" in value or "percentage" in value or "ratio" in value:
        return "%"
    for unit in ("billion", "million", "thousand"):
        if re.search(rf"\b(?:in|usd|dollars? in)\s+{unit}s?\b", value):
            return unit
    return None


def answer_equivalent(candidate: Any, expected: Any, *, rel_tol: float = 0.015, unit_hint: str | None = None) -> bool:
    candidate_text, expected_text = str(candidate or ""), str(expected or "")
    candidate_numbers, expected_numbers = financial_quantities(candidate_text), financial_quantities(expected_text)
    candidate_primary = next((x for x in candidate_numbers if not (1900 <= x["raw"] <= 2100 and x["raw"].is_integer())), None)
    expected_primary = next((x for x in expected_numbers if not (1900 <= x["raw"] <= 2100 and x["raw"].is_integer())), None)

    def in_hint(quantity: dict[str, Any]) -> float:
        if unit_hint in UNIT_SCALE:
            return (float(quantity["scaled"]) / UNIT_SCALE[unit_hint]
                    if quantity["suffix"] else float(quantity["raw"]))
        return float(quantity["scaled"] if quantity["suffix"] else quantity["raw"])

    def comparable_pair(left: dict[str, Any], right: dict[str, Any]) -> tuple[float, float]:
        if left["suffix"] and right["suffix"]:
            return float(left["scaled"]), float(right["scaled"])
        if unit_hint:
            return in_hint(left), in_hint(right)
        if left["suffix"] == "%" or right["suffix"] == "%":
            return (float(left["scaled"] if left["suffix"] == "%" else left["raw"]),
                    float(right["scaled"] if right["suffix"] == "%" else right["raw"]))
        return float(left["raw"]), float(right["raw"])

    expected_tokens = tokenize(expected_text)
    candidate_tokens = tokenize(candidate_text)
    # A quantity-only gold answer is resolved entirely by the quantity check.
    quantity_tokens = {"percent", "percentage", "thousand", "million", "billion", "m", "bn", "b", "usd", "eur"}
    quantity_only = expected_tokens and all(token.isdigit() or token in quantity_tokens for token in expected_tokens)
    if quantity_only and expected_primary:
        if not candidate_primary:
            return False
        left, right = comparable_pair(candidate_primary, expected_primary)
        return math.isclose(float(left), float(right), rel_tol=rel_tol, abs_tol=1e-9)
    expected_yes_no = expected_tokens[0] if expected_tokens and expected_tokens[0] in {"yes", "no"} else None
    candidate_yes_no = candidate_tokens[0] if candidate_tokens and candidate_tokens[0] in {"yes", "no"} else None
    if expected_yes_no and expected_yes_no != candidate_yes_no:
        return False
    direction_pairs = (
        ({"increase", "increased", "improved", "rose", "up", "higher", "above"}, {"decrease", "decreased", "declined", "dropped", "down", "lower", "below"}),
        ({"include", "included", "includes", "including"}, {"exclude", "excluded", "excludes", "excluding"}),
        ({"gain", "gained", "profit", "positive"}, {"loss", "lost", "negative"}),
        ({"more", "larger", "greater", "over"}, {"less", "smaller", "fewer", "under"}),
        ({"before", "earlier"}, {"after", "later"}),
    )
    negations = {"not", "no", "never", "neither", "without"}
    if bool(set(expected_tokens) & negations) != bool(set(candidate_tokens) & negations):
        return False
    for positive, negative in direction_pairs:
        gold_positive, gold_negative = bool(set(expected_tokens) & positive), bool(set(expected_tokens) & negative)
        cand_positive, cand_negative = bool(set(candidate_tokens) & positive), bool(set(candidate_tokens) & negative)
        if (gold_positive and cand_negative and not cand_positive) or (gold_negative and cand_positive and not cand_negative):
            return False
    expected_non_year = [x for x in expected_numbers if not (1900 <= x["raw"] <= 2100 and x["raw"].is_integer())]
    if expected_non_year:
        candidate_non_year = [x for x in candidate_numbers if not (1900 <= x["raw"] <= 2100 and x["raw"].is_integer())]
        if not candidate_primary:
            return False
        left, right = comparable_pair(candidate_primary, expected_primary)
        if not math.isclose(left, right, rel_tol=rel_tol, abs_tol=1e-9):
            return False
        for quantity in expected_non_year:
            if not any(math.isclose(*comparable_pair(item, quantity), rel_tol=rel_tol, abs_tol=1e-9) for item in candidate_non_year):
                return False
    stop = {"a", "an", "and", "as", "at", "by", "for", "from", "has", "in", "is", "of", "on", "or", "the", "to", "was", "were", "with"}
    gold = {t for t in expected_tokens if t not in stop and not (t.isdigit() and 1900 <= int(t) <= 2100)}
    cand = set(candidate_tokens)
    return bool(gold) and len(gold & cand) / len(gold) >= 0.9


def content_sanity(rows: Sequence[dict[str, Any]], *, numeric_fields: Sequence[str], date_fields: Sequence[str]) -> dict[str, Any]:
    if not rows:
        raise ValueError("no rows supplied")
    out: dict[str, Any] = {"row_count_sampled": len(rows), "first": rows[0], "last": rows[-1], "numeric": {}, "dates": {}}
    for field in numeric_fields:
        values = [float(row[field]) for row in rows if isinstance(row.get(field), (int, float)) and math.isfinite(float(row[field]))]
        out["numeric"][field] = {
            "count": len(values), "missing": len(rows) - len(values),
            "min": min(values) if values else None, "max": max(values) if values else None,
            "negative": sum(v < 0 for v in values), "zero": sum(v == 0 for v in values),
            "positive": sum(v > 0 for v in values),
        }
    for field in date_fields:
        values = sorted(str(row[field]) for row in rows if row.get(field) is not None)
        out["dates"][field] = {"count": len(values), "min": values[0] if values else None, "max": values[-1] if values else None}
    return out


def normalized_accession(value: Any) -> str:
    return re.sub(r"[^0-9]", "", str(value or ""))


def values_close(a: Any, b: Any, *, rel_tol: float = 1e-8) -> bool:
    try:
        x, y = float(a), float(b)
    except (TypeError, ValueError):
        return False
    return math.isfinite(x) and math.isfinite(y) and math.isclose(x, y, rel_tol=rel_tol, abs_tol=1e-6)


def interval_score(y: float, lower: float, upper: float, *, alpha: float = 0.2) -> float:
    if not 0.0 < alpha < 1.0 or lower > upper:
        raise ValueError("invalid interval")
    score = upper - lower
    if y < lower:
        score += 2.0 / alpha * (lower - y)
    elif y > upper:
        score += 2.0 / alpha * (y - upper)
    return score


def quantile_coverage(observations: Sequence[float], lowers: Sequence[float], uppers: Sequence[float]) -> float:
    if not observations or not (len(observations) == len(lowers) == len(uppers)):
        raise ValueError("invalid coverage inputs")
    return sum(lo <= y <= hi for y, lo, hi in zip(observations, lowers, uppers)) / len(observations)


def truncate_words(text: Any, limit: int = 350) -> str:
    if limit <= 0:
        raise ValueError("limit must be positive")
    return " ".join(str(text or "").split()[:limit])


def residual_quantiles(residuals: Sequence[float], *, lower: float = 0.1, upper: float = 0.9) -> tuple[float, float]:
    if len(residuals) < 20 or not 0.0 < lower < upper < 1.0:
        raise ValueError("insufficient residuals or invalid quantiles")
    ordered = sorted(float(x) for x in residuals if math.isfinite(float(x)))
    if len(ordered) < 20:
        raise ValueError("insufficient finite residuals")

    def empirical(q: float) -> float:
        position = q * (len(ordered) - 1)
        lo, hi = math.floor(position), math.ceil(position)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo)

    return empirical(lower), empirical(upper)


def horizon_last_residuals(values: Sequence[float], horizon: int) -> list[float]:
    if horizon <= 0 or len(values) <= horizon:
        raise ValueError("invalid horizon")
    return [float(values[t]) - float(values[t - horizon]) for t in range(horizon, len(values))]


def mean_absolute_change_scale(values: Sequence[float]) -> float:
    if len(values) < 2:
        raise ValueError("insufficient values")
    changes = [abs(float(values[t]) - float(values[t - 1])) for t in range(1, len(values))]
    scale = sum(changes) / len(changes)
    if not math.isfinite(scale) or scale <= 1e-12:
        raise ValueError("degenerate scale")
    return scale


def horizon_origin_slices(length: int, horizon: int, min_history: int) -> list[tuple[int, int]]:
    """Return (target index, exclusive history end) pairs for h-step forecasts."""
    if horizon <= 0 or min_history <= 0 or length < min_history + horizon:
        raise ValueError("invalid horizon history")
    return [(target, target - horizon + 1) for target in range(min_history + horizon - 1, length)]


def iso_day(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return str(value)[:10]
