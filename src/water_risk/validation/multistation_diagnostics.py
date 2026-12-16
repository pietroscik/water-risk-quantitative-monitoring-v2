"""Pure-Python multi-station hydrometeorological diagnostics (Linea B & Linea C).

Provides deterministic, zero-interpolation, domain-agnostic cross-station diagnostics
reusable across basins (Secchia, Ombrone, and future national catchments):
  - Elevation vs. mean daily rainfall gradient screening;
  - Pairwise spatial rainfall coherence and distance-decay screening;
  - Synoptic cross-station verification of extreme daily rainfall events (>= threshold)
    with optional downstream discharge wave tracking (d, d+1, d+2);
  - Upstream-to-downstream mainstem discharge coherence and mass-balance inversion screening;
  - Zero-discharge (Q == 0.0) cross-station and heavy-rain forensics;
  - Interannual basin-rainfall vs. discharge coherence strictly on complete years (>= 95%).

Governance constraints:
  - Every output is explicitly tagged diagnostic_only=True, merge_performed=False,
    and scientific_validation_implied=False.
  - Non-finite values (NaN, +/-Inf) are rejected fail-closed; missing days are never
    coerced to 0.0 or interpolated.
  - Controlled test fixtures and empirical series cannot be mixed in the same call.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any


@dataclass(frozen=True)
class StationSeriesInput:
    """Validated daily time series for one station used in multi-station diagnostics."""

    station_id: str
    station_name: str
    network: str
    elevation_m: float
    lon: float
    lat: float
    values: Mapping[date, float]
    unit: str
    is_controlled_test_fixture: bool = False

    def __post_init__(self) -> None:
        if not math.isfinite(self.elevation_m):
            raise ValueError(f"Non-finite elevation_m for {self.station_name}: {self.elevation_m}")
        if not (math.isfinite(self.lon) and -180.0 <= self.lon <= 180.0):
            raise ValueError(f"Invalid longitude for {self.station_name}: {self.lon}")
        if not (math.isfinite(self.lat) and -90.0 <= self.lat <= 90.0):
            raise ValueError(f"Invalid latitude for {self.station_name}: {self.lat}")
        for d, v in self.values.items():
            if v is None or not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
                raise ValueError(
                    f"Non-finite or missing value on {d} for {self.station_name}: {v!r} "
                    "(omit missing dates rather than passing None/NaN/Inf)"
                )


def _assert_homogeneous_fixture_flag(stations: Sequence[StationSeriesInput]) -> bool:
    if not stations:
        raise ValueError("At least one StationSeriesInput is required.")
    flags = {s.is_controlled_test_fixture for s in stations}
    if len(flags) > 1:
        raise ValueError(
            "Cannot mix controlled test fixtures with empirical series in the same diagnostic call."
        )
    return next(iter(flags))


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Great-circle distance in kilometers between two WGS84 points."""
    earth_radius_km = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * earth_radius_km * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def _pearson_r(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0.0 or dy == 0.0:
        return None
    return num / (dx * dy)


def _average_ranks(vals: Sequence[float]) -> list[float]:
    n = len(vals)
    order = sorted(range(n), key=lambda i: vals[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def _spearman_r(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 3 or len(xs) != len(ys):
        return None
    return _pearson_r(_average_ranks(xs), _average_ranks(ys))


def _contiguous_runs(dates_list: Sequence[date]) -> list[tuple[str, str, int]]:
    if not dates_list:
        return []
    ds = sorted(set(dates_list))
    runs: list[tuple[str, str, int]] = []
    start = prev = ds[0]
    for d in ds[1:]:
        if (d - prev).days == 1:
            prev = d
        else:
            runs.append((start.isoformat(), prev.isoformat(), (prev - start).days + 1))
            start = prev = d
    runs.append((start.isoformat(), prev.isoformat(), (prev - start).days + 1))
    return runs


def evaluate_rainfall_elevation_gradient(
    stations: Sequence[StationSeriesInput],
) -> dict[str, Any]:
    """Evaluate descriptive elevation vs. mean daily rainfall relationship across gauges."""
    is_fixture = _assert_homogeneous_fixture_flag(stations)
    if len(stations) < 3:
        raise ValueError("At least 3 stations are required to evaluate an elevation gradient.")

    ordered = sorted(stations, key=lambda s: (s.elevation_m, s.station_name))
    elevs: list[float] = []
    means: list[float] = []
    for s in ordered:
        if not s.values:
            raise ValueError(f"Station {s.station_name} has no valid daily observations.")
        elevs.append(s.elevation_m)
        means.append(statistics.mean(s.values.values()))

    mx = statistics.mean(elevs)
    my = statistics.mean(means)
    denom = sum((x - mx) ** 2 for x in elevs)
    if denom == 0.0:
        raise ValueError("Cannot compute elevation gradient when all stations share the same elevation.")

    slope = sum((x - mx) * (y - my) for x, y in zip(elevs, means, strict=True)) / denom
    intercept = my - slope * mx
    r_p = _pearson_r(elevs, means)
    r_s = _spearman_r(elevs, means)

    per_station = {}
    for s, m in zip(ordered, means, strict=True):
        pred = intercept + slope * s.elevation_m
        per_station[s.station_name] = {
            "station_id": s.station_id,
            "elevation_m": s.elevation_m,
            "valid_days": len(s.values),
            "mean_mm_day": round(m, 4),
            "annual_equiv_mm": round(m * 365.25, 1),
            "predicted_mm_day": round(pred, 3),
            "residual_mm_day": round(m - pred, 3),
        }

    return {
        "diagnostic_only": True,
        "merge_performed": False,
        "scientific_validation_implied": False,
        "is_controlled_test_fixture": is_fixture,
        "station_count": len(ordered),
        "pearson_r": round(r_p, 4) if r_p is not None else None,
        "spearman_r": round(r_s, 4) if r_s is not None else None,
        "slope_mm_day_per_1000m": round(slope * 1000.0, 3),
        "intercept_mm_day": round(intercept, 3),
        "per_station": per_station,
    }


def evaluate_spatial_rainfall_coherence(
    stations: Sequence[StationSeriesInput],
    *,
    min_common_days: int = 30,
) -> dict[str, Any]:
    """Compute pairwise spatial rainfall correlations on common valid days only (no imputation)."""
    is_fixture = _assert_homogeneous_fixture_flag(stations)
    if len(stations) < 2:
        raise ValueError("At least 2 stations are required for spatial coherence screening.")

    ordered = sorted(stations, key=lambda s: (s.elevation_m, s.station_name))
    pairs: list[dict[str, Any]] = []
    per_station: dict[str, dict[str, Any]] = {}

    for i, s1 in enumerate(ordered):
        neighbors_for_s1: list[tuple[str, float | None, float, int]] = []
        for j, s2 in enumerate(ordered):
            if i == j:
                continue
            common = sorted(set(s1.values) & set(s2.values))
            dist = haversine_km(s1.lon, s1.lat, s2.lon, s2.lat)
            if len(common) >= min_common_days:
                xs = [s1.values[d] for d in common]
                ys = [s2.values[d] for d in common]
                r_p = _pearson_r(xs, ys)
                r_s = _spearman_r(xs, ys)
            else:
                r_p = None
                r_s = None
            neighbors_for_s1.append((s2.station_name, r_p, dist, len(common)))
            if i < j:
                pairs.append(
                    {
                        "s1": s1.station_name,
                        "s2": s2.station_name,
                        "dist_km": round(dist, 2),
                        "common_days": len(common),
                        "pearson_r": round(r_p, 4) if r_p is not None else None,
                        "spearman_r": round(r_s, 4) if r_s is not None else None,
                    }
                )
        neighbors_for_s1.sort(key=lambda t: t[2])
        valid_rs = [t[1] for t in neighbors_for_s1 if t[1] is not None]
        nearest = neighbors_for_s1[0]
        per_station[s1.station_name] = {
            "mean_r_others": round(statistics.mean(valid_rs), 4) if valid_rs else None,
            "min_r": round(min(valid_rs), 4) if valid_rs else None,
            "max_r": round(max(valid_rs), 4) if valid_rs else None,
            "nearest_station": nearest[0],
            "nearest_dist_km": round(nearest[2], 2),
            "nearest_r": round(nearest[1], 4) if nearest[1] is not None else None,
        }

    scored_pairs = [p for p in pairs if p["pearson_r"] is not None]
    dist_vs_r = (
        _pearson_r(
            [p["dist_km"] for p in scored_pairs],
            [p["pearson_r"] for p in scored_pairs],
        )
        if len(scored_pairs) >= 3
        else None
    )

    return {
        "diagnostic_only": True,
        "merge_performed": False,
        "scientific_validation_implied": False,
        "is_controlled_test_fixture": is_fixture,
        "pair_count": len(pairs),
        "scored_pair_count": len(scored_pairs),
        "dist_vs_pearson_r": round(dist_vs_r, 4) if dist_vs_r is not None else None,
        "overall_min_pair_r": min((p["pearson_r"] for p in scored_pairs), default=None),
        "overall_median_pair_r": (
            round(statistics.median(p["pearson_r"] for p in scored_pairs), 4) if scored_pairs else None
        ),
        "overall_max_pair_r": max((p["pearson_r"] for p in scored_pairs), default=None),
        "pairs": pairs,
        "per_station_summary": per_station,
    }


def screen_synoptic_rainfall_extremes(
    stations: Sequence[StationSeriesInput],
    *,
    threshold_mm: float = 200.0,
    neighbor_major_mm: float = 100.0,
    neighbor_moderate_mm: float = 50.0,
    discharge_stations: Sequence[StationSeriesInput] | None = None,
) -> dict[str, Any]:
    """Cross-check daily rainfall extremes >= threshold_mm across neighbor gauges and discharge."""
    all_inputs = list(stations) + (list(discharge_stations) if discharge_stations else [])
    is_fixture = _assert_homogeneous_fixture_flag(all_inputs)

    events: list[dict[str, Any]] = []
    for s in sorted(stations, key=lambda x: (x.elevation_m, x.station_name)):
        for d, v in sorted(s.values.items()):
            if v >= threshold_mm:
                neighbors = []
                for other in stations:
                    dist = haversine_km(s.lon, s.lat, other.lon, other.lat)
                    neighbors.append(
                        {
                            "station": other.station_name,
                            "dist_km": round(dist, 1),
                            "elev_m": other.elevation_m,
                            "d_minus_1": other.values.get(d - timedelta(days=1)),
                            "d_same": other.values.get(d),
                            "d_plus_1": other.values.get(d + timedelta(days=1)),
                        }
                    )
                neighbors.sort(key=lambda x: x["dist_km"])

                q_resp: dict[str, dict[str, float | None]] = {}
                if discharge_stations:
                    for qs in discharge_stations:
                        q_resp[qs.station_name] = {
                            "d": qs.values.get(d),
                            "d+1": qs.values.get(d + timedelta(days=1)),
                            "d+2": qs.values.get(d + timedelta(days=2)),
                        }

                major_count = sum(
                    1
                    for nb in neighbors
                    if nb["d_same"] is not None and nb["d_same"] >= neighbor_major_mm
                )
                moderate_count = sum(
                    1
                    for nb in neighbors
                    if nb["d_same"] is not None and nb["d_same"] >= neighbor_moderate_mm
                )
                events.append(
                    {
                        "station": s.station_name,
                        "date": d.isoformat(),
                        "value_mm": v,
                        "stations_ge_major_same_day": major_count,
                        "stations_ge_moderate_same_day": moderate_count,
                        "synoptic_corroboration_flag": (
                            "MULTI_STATION_CORROBORATED_DIAGNOSTIC"
                            if major_count >= 2 or moderate_count >= 3
                            else "ISOLATED_EXTREME_REQUIRES_METROLOGICAL_CHECK"
                        ),
                        "neighbors_by_distance": neighbors,
                        "discharge_response_m3s": q_resp,
                    }
                )

    return {
        "diagnostic_only": True,
        "merge_performed": False,
        "scientific_validation_implied": False,
        "is_controlled_test_fixture": is_fixture,
        "threshold_mm": threshold_mm,
        "extreme_events_count": len(events),
        "events": events,
    }


def evaluate_mainstem_discharge_coherence(
    ordered_stations: Sequence[StationSeriesInput],
    *,
    min_common_days: int = 30,
    inversion_tolerance_m3s: float = 0.01,
    major_inversion_m3s: float = 5.0,
) -> dict[str, Any]:
    """Evaluate upstream->downstream mainstem discharge coherence and mass-balance inversions."""
    is_fixture = _assert_homogeneous_fixture_flag(ordered_stations)
    if len(ordered_stations) < 2:
        raise ValueError("At least 2 ordered stations are required for mainstem coherence.")

    reaches: list[dict[str, Any]] = []
    for i in range(len(ordered_stations) - 1):
        up = ordered_stations[i]
        dn = ordered_stations[i + 1]
        common = sorted(set(up.values) & set(dn.values))
        if len(common) < min_common_days:
            reaches.append(
                {
                    "upstream": up.station_name,
                    "downstream": dn.station_name,
                    "common_days": len(common),
                    "status": "INSUFFICIENT_OVERLAP",
                }
            )
            continue

        xs = [up.values[d] for d in common]
        ys = [dn.values[d] for d in common]
        r0 = _pearson_r(xs, ys)
        common_lag1 = [d for d in common if (d + timedelta(days=1)) in dn.values]
        r_lag1 = (
            _pearson_r(
                [up.values[d] for d in common_lag1],
                [dn.values[d + timedelta(days=1)] for d in common_lag1],
            )
            if len(common_lag1) >= min_common_days
            else None
        )
        mean_up = statistics.mean(xs)
        mean_dn = statistics.mean(ys)
        ratios = [y / x for x, y in zip(xs, ys, strict=True) if x >= 1.0]
        median_ratio = statistics.median(ratios) if ratios else None
        pct_up_gt_dn = 100.0 * sum(
            1 for x, y in zip(xs, ys, strict=True) if x > y + inversion_tolerance_m3s
        ) / len(common)
        pct_major = 100.0 * sum(
            1 for x, y in zip(xs, ys, strict=True) if x > y + major_inversion_m3s
        ) / len(common)

        verdict = (
            "MASS_BALANCE_INVERSION_REVIEW_REQUIRED"
            if (mean_up > mean_dn or pct_major >= 20.0)
            else "COHERENT_MONOTONIC_MEAN_DIAGNOSTIC"
        )
        reaches.append(
            {
                "upstream": up.station_name,
                "downstream": dn.station_name,
                "common_days": len(common),
                "r_lag0": round(r0, 4) if r0 is not None else None,
                "r_lag1_up_to_dn": round(r_lag1, 4) if r_lag1 is not None else None,
                "mean_up": round(mean_up, 3),
                "mean_dn": round(mean_dn, 3),
                "median_dn_over_up_when_up_ge1": round(median_ratio, 3) if median_ratio is not None else None,
                "pct_days_up_gt_dn": round(pct_up_gt_dn, 2),
                "pct_days_up_gt_dn_major": round(pct_major, 2),
                "verdict": verdict,
            }
        )

    return {
        "diagnostic_only": True,
        "merge_performed": False,
        "scientific_validation_implied": False,
        "is_controlled_test_fixture": is_fixture,
        "reach_count": len(reaches),
        "reaches": reaches,
    }


def diagnose_zero_discharge_forensics(
    target_station: StationSeriesInput,
    *,
    reference_stations: Sequence[StationSeriesInput],
    basin_mean_rain: Mapping[date, float] | None = None,
    heavy_rain_threshold_mm: float = 20.0,
) -> dict[str, Any]:
    """Forensic screening of exact zero-discharge days (Q == 0.0) against reference stations & rain."""
    is_fixture = _assert_homogeneous_fixture_flag([target_station, *reference_stations])
    z_dates = sorted(d for d, v in target_station.values.items() if v == 0.0)
    if not z_dates:
        return {
            "diagnostic_only": True,
            "merge_performed": False,
            "scientific_validation_implied": False,
            "is_controlled_test_fixture": is_fixture,
            "station_name": target_station.station_name,
            "total_zeros": 0,
            "zeros_by_year": {},
            "num_contiguous_runs": 0,
            "top5_longest_runs": [],
            "concurrent_reference_q": {},
            "basin_mean_rain_ge_threshold_on_zero_days": 0,
            "max_basin_mean_rain_mm_on_zero_days": None,
        }

    by_year = dict(sorted(Counter(d.year for d in z_dates).items()))
    runs = _contiguous_runs(z_dates)
    longest = sorted(runs, key=lambda t: t[2], reverse=True)[:5]

    concurrent: dict[str, dict[str, Any]] = {}
    for ref in reference_stations:
        if ref.station_id == target_station.station_id:
            continue
        ref_vals = [ref.values[d] for d in z_dates if d in ref.values]
        if ref_vals:
            concurrent[ref.station_name] = {
                "overlap_zero_days": len(ref_vals),
                "ref_also_zero_days": sum(1 for v in ref_vals if v == 0.0),
                "ref_median_m3s": round(statistics.median(ref_vals), 3),
                "ref_mean_m3s": round(statistics.mean(ref_vals), 3),
                "ref_max_m3s": round(max(ref_vals), 3),
            }

    rain_on_z = [basin_mean_rain[d] for d in z_dates if basin_mean_rain and d in basin_mean_rain]
    heavy_count = sum(1 for r in rain_on_z if r >= heavy_rain_threshold_mm)

    return {
        "diagnostic_only": True,
        "merge_performed": False,
        "scientific_validation_implied": False,
        "is_controlled_test_fixture": is_fixture,
        "station_name": target_station.station_name,
        "total_zeros": len(z_dates),
        "first_zero": z_dates[0].isoformat(),
        "last_zero": z_dates[-1].isoformat(),
        "zeros_by_year": by_year,
        "num_contiguous_runs": len(runs),
        "top5_longest_runs": longest,
        "concurrent_reference_q": concurrent,
        "basin_mean_rain_ge_threshold_on_zero_days": heavy_count,
        "max_basin_mean_rain_mm_on_zero_days": round(max(rain_on_z), 2) if rain_on_z else None,
    }


def evaluate_annual_rain_vs_discharge(
    basin_daily_rain: Mapping[date, float],
    discharge_station: StationSeriesInput,
    *,
    min_days_per_year: int = 347,
) -> dict[str, Any]:
    """Interannual basin-rain vs. mean-discharge correlation strictly on complete years (>=95%)."""
    rain_by_y: dict[int, list[float]] = defaultdict(list)
    for d, v in basin_daily_rain.items():
        if not math.isfinite(v):
            raise ValueError(f"Non-finite basin_daily_rain on {d}: {v!r}")
        rain_by_y[d.year].append(v)

    q_by_y: dict[int, list[float]] = defaultdict(list)
    for d, v in discharge_station.values.items():
        q_by_y[d.year].append(v)

    all_years = sorted(set(rain_by_y) | set(q_by_y))
    eligible_years: list[int] = []
    excluded_years: list[int] = []
    xs_rain: list[float] = []
    ys_q: list[float] = []

    for y in all_years:
        if len(rain_by_y.get(y, ())) >= min_days_per_year and len(q_by_y.get(y, ())) >= min_days_per_year:
            eligible_years.append(y)
            xs_rain.append(sum(rain_by_y[y]))
            ys_q.append(statistics.mean(q_by_y[y]))
        else:
            excluded_years.append(y)

    r_p = _pearson_r(xs_rain, ys_q) if len(eligible_years) >= 3 else None
    r_s = _spearman_r(xs_rain, ys_q) if len(eligible_years) >= 3 else None

    return {
        "diagnostic_only": True,
        "merge_performed": False,
        "scientific_validation_implied": False,
        "is_controlled_test_fixture": discharge_station.is_controlled_test_fixture,
        "station_name": discharge_station.station_name,
        "min_days_per_year": min_days_per_year,
        "complete_years_count": len(eligible_years),
        "eligible_years": eligible_years,
        "excluded_incomplete_years": excluded_years,
        "mean_annual_q_m3s": round(statistics.mean(ys_q), 2) if ys_q else None,
        "pearson_r_annual_rain_vs_q": round(r_p, 4) if r_p is not None else None,
        "spearman_r_annual_rain_vs_q": round(r_s, 4) if r_s is not None else None,
    }
