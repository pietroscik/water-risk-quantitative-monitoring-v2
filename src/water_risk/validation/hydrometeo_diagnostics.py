"""Pure-Python hydrometeorological diagnostic screening primitives (Linea B & Linea C).

Provides deterministic, reproducible, zero-interpolation diagnostic functions:
  - Daily gap, missingness, and >=30-day inactivity spell calculation;
  - Non-parametric Pettitt change-point screening (explicitly tagged screening_only);
  - Extreme daily value screening preserving raw quality flags without P->V promotion;
  - Dual-network overlap comparison (e.g. ARPAE simnpr vs idrost) without merging series.

Every diagnostic output carries an explicit DatasetLifecycleStatus enforcing separation
between controlled test runs (Linea C) and unvalidated empirical diagnostics (Linea B).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from water_risk.validation.dataset_status import (
    DataAcquisitionStatus,
    DataQualityStatus,
    DatasetLifecycleStatus,
    ModelApprovalStatus,
    ScientificUseStatus,
)


@dataclass(frozen=True)
class DailyObservation:
    """Single daily hydrometeorological record preserving raw quality flag and unit."""

    obs_date: date
    value: float | None
    raw_flag: str
    unit: str


def build_controlled_test_lifecycle(subject_id: str, rationale: str = "") -> DatasetLifecycleStatus:
    """Construct the canonical non-empirical status for Linea C controlled test fixtures."""
    return DatasetLifecycleStatus(
        subject_id=subject_id,
        data_acquisition_status=DataAcquisitionStatus.SYNTHETIC_CONTROLLED_TEST_FIXTURE,
        data_quality_status=DataQualityStatus.UNAUDITED,
        scientific_use_status=ScientificUseStatus.CONTROLLED_SOFTWARE_TEST_ONLY,
        model_approval_status=ModelApprovalStatus.CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL,
        scientific_data_or_model_approved_global=False,
        governance_rationale=rationale or "Controlled synthetic test fixture (non-empirical).",
    )


def compute_daily_gap_metrics(
    valid_dates: Iterable[date],
    *,
    window_start: date,
    window_end: date,
    inactivity_threshold_days: int = 30,
) -> dict[str, Any]:
    """Compute exact coverage, missingness %, max contiguous gap, and inactivity spells."""
    if window_end < window_start:
        raise ValueError(f"window_end ({window_end}) must be >= window_start ({window_start})")

    window_days = (window_end - window_start).days + 1
    valid_in_win = {d for d in valid_dates if window_start <= d <= window_end}

    missing_count = 0
    cur_start: date | None = None
    cur_len = 0
    gaps: list[tuple[int, date, date]] = []

    for offset in range(window_days):
        d = window_start + timedelta(days=offset)
        if d not in valid_in_win:
            missing_count += 1
            if cur_start is None:
                cur_start = d
                cur_len = 1
            else:
                cur_len += 1
        elif cur_start is not None:
            gaps.append((cur_len, cur_start, d - timedelta(days=1)))
            cur_start = None
            cur_len = 0
    if cur_start is not None:
        gaps.append((cur_len, cur_start, window_end))

    max_gap = max(gaps, key=lambda g: g[0]) if gaps else (0, None, None)
    inactive = [
        {"days": g[0], "start": g[1].isoformat(), "end": g[2].isoformat()}
        for g in gaps
        if g[0] >= inactivity_threshold_days
    ]

    return {
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
        "window_days": window_days,
        "valid_days_in_window": window_days - missing_count,
        "missing_days_in_window": missing_count,
        "missing_pct": round((missing_count / window_days) * 100.0, 3),
        "total_gap_spells": len(gaps),
        "max_gap_days": max_gap[0],
        "max_gap_span": (
            f"{max_gap[1].isoformat()}..{max_gap[2].isoformat()}"
            if max_gap[1] and max_gap[2]
            else None
        ),
        "inactivity_spells_count": len(inactive),
        "inactivity_spells": inactive,
    }


def pettitt_change_point_screening(
    values: Sequence[float],
    years: Sequence[int],
    *,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Non-parametric Pettitt screening test on annual series (strictly screening_only)."""
    if len(values) != len(years):
        raise ValueError("values and years must have identical length")
    n = len(values)
    caveat = (
        "Screening statistico non parametrico su aggregati annui: puo' risentire di anni incompleti, "
        "stagionalita', autocorrelazione e variazioni di copertura. NON costituisce da solo una "
        "dimostrazione di discontinuita' fisica o strumentale."
    )
    if n < 8:
        return {
            "role": "screening_only",
            "status": "INSUFFICIENT_YEARS",
            "n_years": n,
            "methodological_caveat": caveat,
        }

    u_vals: list[float] = []
    for t in range(1, n):
        s = 0.0
        for i in range(t):
            vi = values[i]
            for j in range(t, n):
                vj = values[j]
                if vj > vi:
                    s += 1.0
                elif vj < vi:
                    s -= 1.0
        u_vals.append(s)

    abs_u = [abs(u) for u in u_vals]
    k_max = max(abs_u)
    idx = abs_u.index(k_max)
    p_approx = min(1.0, 2.0 * math.exp((-6.0 * (k_max**2)) / (n**3 + n**2)))
    before = values[: idx + 1]
    after = values[idx + 1 :]
    mean_b = sum(before) / len(before)
    mean_a = sum(after) / len(after)

    return {
        "role": "screening_only",
        "status": "COMPUTED",
        "n_years": n,
        "K": round(k_max, 2),
        "p_approx": round(p_approx, 4),
        "alpha": alpha,
        "flagged_for_metadata_review": p_approx < alpha,
        "change_year_after": years[idx],
        "change_year_start_new_regime": years[idx + 1],
        "mean_before": round(mean_b, 4),
        "mean_after": round(mean_a, 4),
        "pct_shift": round(((mean_a - mean_b) / mean_b) * 100.0, 2) if mean_b != 0 else None,
        "methodological_caveat": caveat,
    }


def screen_extreme_daily_values(
    observations: Sequence[DailyObservation],
    *,
    high_threshold: float,
    allow_negative: bool = False,
) -> dict[str, Any]:
    """Flag extreme or negative daily values while strictly preserving raw flags (never P->V)."""
    extremes: list[dict[str, Any]] = []
    negatives: list[dict[str, Any]] = []
    unclassified_flags: list[dict[str, Any]] = []

    for obs in observations:
        if obs.value is None:
            continue
        if obs.raw_flag.strip() == "":
            unclassified_flags.append(
                {
                    "date": obs.obs_date.isoformat(),
                    "value": obs.value,
                    "raw_flag": obs.raw_flag,
                    "handling": "PRESERVE_AS_UNCLASSIFIED_OR_MISSING_NEVER_RECLASSIFY_AS_VALID",
                }
            )
        if not allow_negative and obs.value < 0.0:
            negatives.append(
                {
                    "date": obs.obs_date.isoformat(),
                    "value": obs.value,
                    "raw_flag": obs.raw_flag,
                    "unit": obs.unit,
                }
            )
        if obs.value >= high_threshold:
            extremes.append(
                {
                    "date": obs.obs_date.isoformat(),
                    "value": obs.value,
                    "raw_flag": obs.raw_flag,
                    "unit": obs.unit,
                }
            )

    extremes.sort(key=lambda r: r["value"], reverse=True)
    return {
        "high_threshold": high_threshold,
        "extremes_count": len(extremes),
        "extremes": extremes,
        "negatives_count": len(negatives),
        "negatives": negatives,
        "unclassified_empty_flags_count": len(unclassified_flags),
        "unclassified_empty_flags": unclassified_flags,
        "note": (
            "Solo diagnostica dei valori osservati; non attribuisce cause strumentali senza "
            "metadati e non promuove mai flag P o vuoti a V."
        ),
    }


def compare_network_overlap(
    series_a: Mapping[date, float],
    series_b: Mapping[date, float],
    *,
    label_a: str,
    label_b: str,
    exact_tol: float = 1e-6,
) -> dict[str, Any]:
    """Compare two co-located daily networks (e.g. ARPAE simnpr vs idrost) WITHOUT merging them."""
    common_dates = sorted(set(series_a) & set(series_b))
    only_a = len(set(series_a) - set(series_b))
    only_b = len(set(series_b) - set(series_a))

    if not common_dates:
        return {
            "label_a": label_a,
            "label_b": label_b,
            "overlap_days": 0,
            "only_in_a_days": only_a,
            "only_in_b_days": only_b,
            "merge_performed": False,
            "status": "NO_TEMPORAL_OVERLAP",
        }

    diffs = [series_a[d] - series_b[d] for d in common_dates]
    abs_diffs = [abs(x) for x in diffs]
    exact_matches = sum(1 for ad in abs_diffs if ad <= exact_tol)
    n = len(common_dates)
    mae = sum(abs_diffs) / n
    bias = sum(diffs) / n
    max_abs = max(abs_diffs)

    # Pearson correlation over common_dates
    va = [series_a[d] for d in common_dates]
    vb = [series_b[d] for d in common_dates]
    ma = sum(va) / n
    mb = sum(vb) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(va, vb, strict=True))
    den_a = math.sqrt(sum((x - ma) ** 2 for x in va))
    den_b = math.sqrt(sum((y - mb) ** 2 for y in vb))
    corr = round(num / (den_a * den_b), 6) if den_a > 0 and den_b > 0 else None

    return {
        "label_a": label_a,
        "label_b": label_b,
        "overlap_start": common_dates[0].isoformat(),
        "overlap_end": common_dates[-1].isoformat(),
        "overlap_days": n,
        "only_in_a_days": only_a,
        "only_in_b_days": only_b,
        "exact_match_pct": round((exact_matches / n) * 100.0, 3),
        "mean_bias_a_minus_b": round(bias, 4),
        "mae": round(mae, 4),
        "max_abs_diff": round(max_abs, 4),
        "pearson_r": corr,
        "merge_performed": False,
        "governance_note": (
            "Diagnostica di confronto sovrapposizione: le due reti restano rigorosamente separate "
            "e NON vengono accorpate automaticamente."
        ),
    }
