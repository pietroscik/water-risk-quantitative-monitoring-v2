"""Unit and local empirical regression tests for multi-station diagnostics (Linea B & C)."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from water_risk.acquisition.arpae_dext3r_adapter import audit_dext3r_multiblock_csv_file
from water_risk.validation.multistation_diagnostics import (
    StationSeriesInput,
    diagnose_zero_discharge_forensics,
    evaluate_annual_rain_vs_discharge,
    evaluate_mainstem_discharge_coherence,
    evaluate_rainfall_elevation_gradient,
    evaluate_spatial_rainfall_coherence,
    screen_synoptic_rainfall_extremes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEXT3R_RAW_DIR = REPO_ROOT / "data" / "raw" / "phase1_hydrometeo" / "secchia_itb" / "dext3r"


def _make_daily_series(
    start: date,
    values: list[float],
) -> dict[date, float]:
    return {start + timedelta(days=i): v for i, v in enumerate(values)}


def test_station_input_validation_and_fixture_mixing_guards() -> None:
    """Reject NaN/Inf/None/bad coords fail-closed and prohibit mixing test fixtures with empirical data."""
    d0 = date(2020, 1, 1)
    with pytest.raises(ValueError, match="Non-finite elevation_m"):
        StationSeriesInput("s1", "S1", "simnpr", float("nan"), 10.5, 44.5, {d0: 1.0}, "KG/M**2", True)
    with pytest.raises(ValueError, match="Invalid longitude"):
        StationSeriesInput("s1", "S1", "simnpr", 500.0, 190.0, 44.5, {d0: 1.0}, "KG/M**2", True)
    with pytest.raises(ValueError, match="Invalid latitude"):
        StationSeriesInput("s1", "S1", "simnpr", 500.0, 10.5, -95.0, {d0: 1.0}, "KG/M**2", True)
    with pytest.raises(ValueError, match="Non-finite or missing value"):
        StationSeriesInput("s1", "S1", "simnpr", 500.0, 10.5, 44.5, {d0: float("inf")}, "KG/M**2", True)
    with pytest.raises(ValueError, match="Non-finite or missing value"):
        StationSeriesInput("s1", "S1", "simnpr", 500.0, 10.5, 44.5, {d0: None}, "KG/M**2", True)  # type: ignore[dict-item]

    s_fix = StationSeriesInput("s1", "S1", "simnpr", 100.0, 10.5, 44.5, {d0: 1.0}, "KG/M**2", True)
    s_emp = StationSeriesInput("s2", "S2", "simnpr", 500.0, 10.6, 44.5, {d0: 2.0}, "KG/M**2", False)
    with pytest.raises(ValueError, match="Cannot mix controlled test fixtures with empirical series"):
        evaluate_spatial_rainfall_coherence([s_fix, s_emp])


def test_rainfall_elevation_gradient_and_spatial_coherence_controlled() -> None:
    """Controlled fixtures verify exact elevation slope, distance decay, and zero-imputation overlap."""
    d0 = date(2020, 1, 1)
    base_pattern = [0.0, 5.0, 12.0, 0.0, 25.0, 2.0, 0.0, 18.0, 4.0, 0.0] * 4  # 40 days

    low = StationSeriesInput(
        "s_low",
        "Low",
        "simnpr",
        100.0,
        10.70,
        44.60,
        _make_daily_series(d0, [v * 0.5 for v in base_pattern]),
        "KG/M**2",
        is_controlled_test_fixture=True,
    )
    mid = StationSeriesInput(
        "s_mid",
        "Mid",
        "simnpr",
        600.0,
        10.60,
        44.45,
        _make_daily_series(d0, [v * 1.0 + (i % 3) * 0.5 for i, v in enumerate(base_pattern)]),
        "KG/M**2",
        is_controlled_test_fixture=True,
    )
    high = StationSeriesInput(
        "s_high",
        "High",
        "simnpr",
        1100.0,
        10.50,
        44.30,
        _make_daily_series(d0, [v * 1.5 + (i % 5) * 2.0 for i, v in enumerate(base_pattern)]),
        "KG/M**2",
        is_controlled_test_fixture=True,
    )
    sparse = StationSeriesInput(
        "s_sparse",
        "Sparse",
        "simnpr",
        300.0,
        10.65,
        44.50,
        {d0: 1.0, d0 + timedelta(days=1): 2.0},  # only 2 days -> below min_common_days=30
        "KG/M**2",
        is_controlled_test_fixture=True,
    )

    grad = evaluate_rainfall_elevation_gradient([low, mid, high])
    assert grad["diagnostic_only"] is True
    assert grad["merge_performed"] is False
    assert grad["scientific_validation_implied"] is False
    assert grad["is_controlled_test_fixture"] is True
    assert grad["spearman_r"] == pytest.approx(1.0, abs=1e-6)
    assert grad["slope_mm_day_per_1000m"] > 0.0

    spatial = evaluate_spatial_rainfall_coherence([low, mid, high, sparse], min_common_days=30)
    assert spatial["diagnostic_only"] is True
    assert spatial["merge_performed"] is False
    assert spatial["pair_count"] == 6
    assert spatial["scored_pair_count"] == 3  # sparse pairs stay None (no zero imputation)
    assert spatial["per_station_summary"]["Sparse"]["mean_r_others"] is None


def test_synoptic_extreme_corroborated_vs_isolated_spike() -> None:
    """Distinguish multi-station corroborated storm (+ discharge wave) from an isolated spike."""
    d0 = date(2020, 10, 1)
    # Day 5 (2020-10-06): real storm across all 3 gauges + discharge wave
    # Day 15 (2020-10-16): isolated spike on G1 only while G2 and G3 read 0.0
    g1_vals = [0.0] * 25
    g2_vals = [0.0] * 25
    g3_vals = [0.0] * 25
    g1_vals[5], g2_vals[5], g3_vals[5] = 215.0, 140.0, 110.0
    g1_vals[15], g2_vals[15], g3_vals[15] = 230.0, 0.0, 0.0

    q_vals = [10.0] * 25
    q_vals[5], q_vals[6], q_vals[7] = 85.0, 220.0, 140.0

    g1 = StationSeriesInput("g1", "G1", "simnpr", 1000.0, 10.4, 44.3, _make_daily_series(d0, g1_vals), "KG/M**2", True)
    g2 = StationSeriesInput("g2", "G2", "simnpr", 950.0, 10.45, 44.31, _make_daily_series(d0, g2_vals), "KG/M**2", True)
    g3 = StationSeriesInput("g3", "G3", "simnpr", 900.0, 10.50, 44.32, _make_daily_series(d0, g3_vals), "KG/M**2", True)
    q_dn = StationSeriesInput("q1", "Q_Down", "idrtl9", 50.0, 10.9, 44.7, _make_daily_series(d0, q_vals), "M**3/S", True)

    res = screen_synoptic_rainfall_extremes([g1, g2, g3], threshold_mm=200.0, discharge_stations=[q_dn])
    assert res["diagnostic_only"] is True
    assert res["extreme_events_count"] == 2
    by_date = {e["date"]: e for e in res["events"]}
    assert by_date["2020-10-06"]["synoptic_corroboration_flag"] == "MULTI_STATION_CORROBORATED_DIAGNOSTIC"
    assert by_date["2020-10-06"]["stations_ge_major_same_day"] == 3
    assert by_date["2020-10-06"]["discharge_response_m3s"]["Q_Down"] == {"d": 85.0, "d+1": 220.0, "d+2": 140.0}
    assert by_date["2020-10-16"]["synoptic_corroboration_flag"] == "ISOLATED_EXTREME_REQUIRES_METROLOGICAL_CHECK"
    assert by_date["2020-10-16"]["stations_ge_major_same_day"] == 1


def test_mainstem_coherence_zero_forensics_and_annual_complete_years_filter() -> None:
    """Verify inversion detection, zero forensics, and strict >=95% complete-year filtering."""
    d0 = date(2019, 1, 1)
    n_days = 40
    up_vals = [10.0 + (i % 7) * 3.0 for i in range(n_days)]
    mid_vals = [v * 1.5 for v in up_vals]
    # Simulate an inversion downstream (dn < mid systematically)
    dn_vals = [v * 0.6 for v in mid_vals]
    # Inject 5 consecutive zeros on up_vals (days 10..14) including 1 heavy-rain day
    for k in range(10, 15):
        up_vals[k] = 0.0

    s_up = StationSeriesInput("u", "Up", "idrtl9", 300.0, 10.5, 44.4, _make_daily_series(d0, up_vals), "M**3/S", True)
    s_mid = StationSeriesInput("m", "Mid", "idrtl9", 100.0, 10.7, 44.6, _make_daily_series(d0, mid_vals), "M**3/S", True)
    s_dn = StationSeriesInput("d", "Down", "idrtl9", 40.0, 10.9, 44.8, _make_daily_series(d0, dn_vals), "M**3/S", True)

    coherence = evaluate_mainstem_discharge_coherence([s_up, s_mid, s_dn], min_common_days=30)
    assert coherence["reaches"][0]["verdict"] == "COHERENT_MONOTONIC_MEAN_DIAGNOSTIC"
    assert coherence["reaches"][1]["verdict"] == "MASS_BALANCE_INVERSION_REVIEW_REQUIRED"
    assert coherence["reaches"][1]["mean_up"] > coherence["reaches"][1]["mean_dn"]

    rain = {d0 + timedelta(days=i): (35.0 if i == 12 else 0.0) for i in range(n_days)}
    zf = diagnose_zero_discharge_forensics(s_up, reference_stations=[s_mid, s_dn], basin_mean_rain=rain)
    assert zf["total_zeros"] == 5
    assert zf["num_contiguous_runs"] == 1
    assert zf["top5_longest_runs"][0][2] == 5
    assert zf["concurrent_reference_q"]["Mid"]["ref_also_zero_days"] == 0
    assert zf["basin_mean_rain_ge_threshold_on_zero_days"] == 1
    assert zf["max_basin_mean_rain_mm_on_zero_days"] == 35.0

    # Annual rain vs discharge: 3 complete years + 1 partial year (only 100 days -> must be excluded!)
    rain_annual: dict[date, float] = {}
    q_annual: dict[date, float] = {}
    for y, mult in ((2018, 1.0), (2019, 2.0), (2020, 3.0)):
        start_y = date(y, 1, 1)
        for offset in range(365):
            day = start_y + timedelta(days=offset)
            rain_annual[day] = 2.0 * mult
            q_annual[day] = 10.0 * mult
    for offset in range(100):
        day = date(2021, 1, 1) + timedelta(days=offset)
        rain_annual[day] = 99.0
        q_annual[day] = 1.0

    q_st = StationSeriesInput("q", "Q_Test", "idrtl9", 50.0, 10.9, 44.7, q_annual, "M**3/S", True)
    ann = evaluate_annual_rain_vs_discharge(rain_annual, q_st, min_days_per_year=347)
    assert ann["complete_years_count"] == 3
    assert ann["eligible_years"] == [2018, 2019, 2020]
    assert ann["excluded_incomplete_years"] == [2021]
    assert ann["pearson_r_annual_rain_vs_q"] == pytest.approx(1.0, abs=1e-6)


def _all_27_dext3r_csvs_present() -> bool:
    csv_manifests = list(DEXT3R_RAW_DIR.glob("dexter-*.csv.manifest.json"))
    if len(csv_manifests) < 27:
        return False
    return all(
        (DEXT3R_RAW_DIR / f"dexter-{m.name.removeprefix('dexter-').removesuffix('.csv.manifest.json')}.csv").is_file()
        for m in csv_manifests
    )


@pytest.mark.skipif(
    not _all_27_dext3r_csvs_present(),
    reason="Real Dext3r raw CSV/ZIP binaries are gitignored; executed locally (skipped in CI).",
)
def test_local_empirical_secchia_26_station_diagnostic_regression() -> None:
    """Local regression: reproduces key Secchia 15-simnpr + 11-idrtl9 multi-station diagnostic findings."""
    simnpr: dict[str, StationSeriesInput] = {}
    idrtl9: dict[str, StationSeriesInput] = {}

    for csv_mpath in sorted(DEXT3R_RAW_DIR.glob("dexter-*.csv.manifest.json")):
        meta = json.loads(csv_mpath.read_text(encoding="utf-8"))
        req = meta["dext3r_request_id"]
        w_start_s, w_end_s = meta["reference_period"].split("..")
        audit = audit_dext3r_multiblock_csv_file(
            DEXT3R_RAW_DIR / f"dexter-{req}.csv",
            manifest_path=csv_mpath,
            parent_zip_path=DEXT3R_RAW_DIR / f"dexter-{req}.zip",
            parent_zip_manifest_path=DEXT3R_RAW_DIR / f"dexter-{req}.zip.manifest.json",
            window_start=date.fromisoformat(w_start_s),
            window_end=date.fromisoformat(w_end_s),
        )
        st = StationSeriesInput(
            station_id=meta["station_id"],
            station_name=meta["station_name"],
            network=meta["network"],
            elevation_m=audit.elevation_m,
            lon=audit.coords_wgs84[0],
            lat=audit.coords_wgs84[1],
            values={
                obs.obs_date: obs.value
                for obs in audit.normalized_window_observations
                if obs.value is not None
            },
            unit=meta["unit"],
            is_controlled_test_fixture=False,
        )
        if meta["network"] == "simnpr":
            simnpr[st.station_name] = st
        elif meta["network"] == "idrtl9":
            idrtl9[st.station_name] = st

    assert len(simnpr) == 15
    assert len(idrtl9) == 11

    grad = evaluate_rainfall_elevation_gradient(list(simnpr.values()))
    assert grad["spearman_r"] == pytest.approx(0.9, abs=1e-3)
    assert grad["pearson_r"] == pytest.approx(0.7811, abs=1e-3)

    spatial = evaluate_spatial_rainfall_coherence(list(simnpr.values()))
    assert spatial["pair_count"] == 105
    assert spatial["dist_vs_pearson_r"] == pytest.approx(-0.824, abs=1e-3)

    extremes = screen_synoptic_rainfall_extremes(list(simnpr.values()), threshold_mm=200.0)
    assert extremes["extreme_events_count"] == 3
    assert all(e["synoptic_corroboration_flag"] == "MULTI_STATION_CORROBORATED_DIAGNOSTIC" for e in extremes["events"])

    mainstem_order = [
        idrtl9[name]
        for name in ("Gatta", "Ponte Cavola", "Lugo", "Rubiera SS9", "Ponte Alto", "Ponte Bacchello", "Pioppa")
    ]
    mainstem = evaluate_mainstem_discharge_coherence(mainstem_order)
    rubiera_to_pa = next(r for r in mainstem["reaches"] if r["upstream"] == "Rubiera SS9")
    assert rubiera_to_pa["verdict"] == "MASS_BALANCE_INVERSION_REVIEW_REQUIRED"
    assert rubiera_to_pa["pct_days_up_gt_dn_major"] == pytest.approx(35.19, abs=0.05)

    lugo_zf = diagnose_zero_discharge_forensics(
        idrtl9["Lugo"],
        reference_stations=[idrtl9["Ponte Alto"], idrtl9["Ponte Bacchello"], idrtl9["Pioppa"]],
    )
    assert lugo_zf["total_zeros"] == 271
    assert lugo_zf["concurrent_reference_q"]["Ponte Alto"]["ref_also_zero_days"] == 0
    assert lugo_zf["concurrent_reference_q"]["Ponte Bacchello"]["ref_also_zero_days"] == 0
    assert lugo_zf["concurrent_reference_q"]["Pioppa"]["ref_also_zero_days"] == 0
