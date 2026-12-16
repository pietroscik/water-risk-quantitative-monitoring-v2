"""Unit, contract, provenance, and local empirical regression tests for SIR Toscana adapter (Linea B1)."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from water_risk.acquisition.sir_toscana_adapter import (
    SirAnomalyScreeningVerdict,
    SirCoverageVerdict,
    SirMetrologicalVerdict,
    SirToscanaContractError,
    SirToscanaMalformedFileError,
    SirToscanaUnsupportedFormatError,
    SirVariableKind,
    VerifiedSirToscanaProvenance,
    audit_sir_toscana_json_file,
    parse_sir_toscana_json_text,
    validate_and_audit_sir_toscana_series,
    verify_sir_json_against_manifest,
)
from water_risk.validation.dataset_status import (
    DataAcquisitionStatus,
    DataQualityStatus,
)
from water_risk.validation.multistation_diagnostics import (
    StationSeriesInput,
    evaluate_annual_rain_vs_discharge,
    evaluate_spatial_rainfall_coherence,
    screen_synoptic_rainfall_extremes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
OMBRONE_RAW_DIR = REPO_ROOT / "data" / "raw" / "phase1_itc_ombrone"


def _build_sir_feature(
    *,
    codice: str = "TOS01001284",
    nome: str = "Radda in Chianti",
    comune: str = "Radda in Chianti",
    provincia: str = "SI",
    quota: str = "495.00 mslm",
    unit: str = "mm",
    tipo_dati: str = "PLUVIOMETRIA - Aggregazione a 24 ore (0-24)",
    coords: list[Any] | None = None,
    serie: list[dict[str, Any]] | None = None,
) -> str:
    doc = {
        "type": "Feature",
        "geometry": {
            "type": "Point",
            "coordinates": coords if coords is not None else [11.3791108131409, 43.4860264800064],
        },
        "properties": {
            "Codice": codice,
            "Nome": nome,
            "Comune": comune,
            "Provincia": provincia,
            "Quota": quota,
            "UnitaMisura": unit,
            "TipoDati": tipo_dati,
            "SerieDati": (
                serie
                if serie is not None
                else [
                    {"Data": "2020-01-01 00:00:00", "Valore": " 12.5 ", "TipoValore": "V"},
                    {"Data": "2020-01-02 00:00:00", "Valore": "0.0", "TipoValore": "P"},
                    {"Data": "2020-01-03 00:00:00", "Valore": "", "TipoValore": "@"},
                    {"Data": "2020-01-04 00:00:00", "Valore": "47.7", "TipoValore": ""},
                    {"Data": "2020-01-05 00:00:00", "Valore": "5.0", "TipoValore": "A"},
                ]
            ),
        },
    }
    return json.dumps(doc)


def test_sir_unforgeable_provenance_verbatim_text_and_flag_non_promotion(tmp_path: Path) -> None:
    """Verify unforgeable SHA-256 token, verbatim raw_value_text, and zero P->V or empty-flag promotion."""
    json_path = tmp_path / "p_TOS01001284.json"
    raw_text = _build_sir_feature()
    json_path.write_text(raw_text, encoding="utf-8")
    raw_bytes = json_path.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()

    # 1. Direct instantiation of VerifiedSirToscanaProvenance is blocked
    with pytest.raises(SirToscanaContractError, match="cannot be instantiated directly"):
        VerifiedSirToscanaProvenance(
            json_verified_against_manifest=True,
            computed_json_sha256=sha,
            manifest_path="fake.manifest.json",
            _token=object(),
        )

    # 2. Forged dict passed as verified_provenance is rejected
    parsed = parse_sir_toscana_json_text(raw_text)
    with pytest.raises(SirToscanaContractError, match="arbitrary dicts/booleans are rejected"):
        validate_and_audit_sir_toscana_series(
            parsed,
            window_start=date(2020, 1, 1),
            window_end=date(2020, 1, 5),
            verified_provenance={"json_verified_against_manifest": True},  # type: ignore[arg-type]
        )

    # 3. Valid manifest -> ACQUIRED_SHA256_VERIFIED; flags strictly preserved without promotion
    manifest_path = tmp_path / "p_TOS01001284.json.manifest.json"
    manifest_path.write_text(
        json.dumps({"original_filename": json_path.name, "size_bytes": len(raw_bytes), "sha256": sha}),
        encoding="utf-8",
    )
    audit = audit_sir_toscana_json_file(
        json_path,
        manifest_path=manifest_path,
        window_start=date(2020, 1, 1),
        window_end=date(2020, 1, 5),
    )
    assert audit.sha256_verification["json_verified_against_manifest"] is True
    assert audit.lifecycle_status.data_acquisition_status == DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED
    assert audit.lifecycle_status.scientific_data_or_model_approved_global is False
    assert audit.metrological_validation_status == SirMetrologicalVerdict.PENDING_OFFICIAL_STATION_METADATA_AND_FLAG_AUDIT

    # Verbatim text preserved; P stays P (not V); @, '', and 'A' yield value=None
    obs = audit.normalized_window_observations
    assert obs[0].raw_value_text == " 12.5 " and obs[0].value == 12.5 and obs[0].raw_flag == "V"
    assert obs[1].value == 0.0 and obs[1].raw_flag == "P"
    assert obs[2].value is None and obs[2].raw_flag == "@"
    assert obs[3].value is None and obs[3].raw_flag == ""
    assert obs[4].value is None and obs[4].raw_flag == "A"

    assert audit.validated_V_days_in_window == 1
    assert audit.prevalidated_P_days_in_window == 1
    assert audit.explicit_missing_at_days_in_window == 1
    assert audit.unclassified_flag_days_in_window == 2
    assert audit.unclassified_flag_counts == {"": 1, "A": 1}
    assert audit.valid_numeric_days_in_window == 2
    assert audit.numeric_zero_days_in_window == 1
    assert audit.anomaly_screening_status == SirAnomalyScreeningVerdict.REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES

    # 4. Tampered JSON -> SHA-256 mismatch
    json_path.write_text(raw_text + " ", encoding="utf-8")
    with pytest.raises(SirToscanaContractError, match="Size mismatch|SHA-256 mismatch"):
        verify_sir_json_against_manifest(json_path, manifest_path)


def test_sir_distinguishes_unsupported_format_vs_malformed_vs_contract_errors() -> None:
    """Verify clear error separation across unsupported format, malformed file, and contract violation."""
    # Unsupported formats
    with pytest.raises(SirToscanaUnsupportedFormatError, match="FeatureCollection"):
        parse_sir_toscana_json_text(json.dumps({"type": "FeatureCollection", "features": []}))

    with pytest.raises(SirToscanaUnsupportedFormatError, match="Unsupported SIR Toscana TipoDati"):
        parse_sir_toscana_json_text(_build_sir_feature(tipo_dati="TERMOMETRIA - Media giornaliera", unit="C"))

    # Water level cannot be ingested as discharge
    with pytest.raises(SirToscanaContractError, match="Water level series"):
        parse_sir_toscana_json_text(_build_sir_feature(tipo_dati="IDROMETRIA - Livello idrometrico", unit="m"))

    # Malformed files
    with pytest.raises(SirToscanaMalformedFileError, match="Empty"):
        parse_sir_toscana_json_text("   ")
    with pytest.raises(SirToscanaMalformedFileError, match="Invalid JSON"):
        parse_sir_toscana_json_text("{not-json")
    with pytest.raises(SirToscanaMalformedFileError, match="Non-finite Valore"):
        parse_sir_toscana_json_text(
            _build_sir_feature(serie=[{"Data": "2020-01-01 00:00:00", "Valore": "NaN", "TipoValore": "V"}])
        )
    with pytest.raises(SirToscanaMalformedFileError, match="Invalid/non-finite longitude"):
        parse_sir_toscana_json_text(_build_sir_feature(coords=[195.0, 43.4]))
    with pytest.raises(SirToscanaMalformedFileError, match="Duplicate observation date"):
        parse_sir_toscana_json_text(
            _build_sir_feature(
                serie=[
                    {"Data": "2020-01-01 00:00:00", "Valore": "1.0", "TipoValore": "V"},
                    {"Data": "2020-01-01 00:00:00", "Valore": "2.0", "TipoValore": "V"},
                ]
            )
        )
    with pytest.raises(SirToscanaMalformedFileError, match="Out-of-order observation date"):
        parse_sir_toscana_json_text(
            _build_sir_feature(
                serie=[
                    {"Data": "2020-01-02 00:00:00", "Valore": "1.0", "TipoValore": "V"},
                    {"Data": "2020-01-01 00:00:00", "Valore": "2.0", "TipoValore": "V"},
                ]
            )
        )

    # Registry contract mismatches
    parsed_unknown = parse_sir_toscana_json_text(_build_sir_feature(codice="TOS99999999"))
    with pytest.raises(SirToscanaContractError, match="does NOT match any entry"):
        validate_and_audit_sir_toscana_series(parsed_unknown, is_controlled_test_fixture=True)

    parsed_bad_name = parse_sir_toscana_json_text(_build_sir_feature(nome="Stazione Inventata"))
    with pytest.raises(SirToscanaContractError, match="Station name mismatch"):
        validate_and_audit_sir_toscana_series(parsed_bad_name, is_controlled_test_fixture=True)


def test_ombrone_b1_all_14_sir_manifests_present_and_well_formed() -> None:
    """CI-safe check: all 14 SIR Toscana series manifests exist with immutable transformations=[]."""
    manifests = sorted(
        list(OMBRONE_RAW_DIR.glob("p_TOS*.json.manifest.json"))
        + list(OMBRONE_RAW_DIR.glob("q_TOS*.json.manifest.json"))
    )
    assert len(manifests) == 14
    for mpath in manifests:
        m = json.loads(mpath.read_text(encoding="utf-8"))
        assert m["transformations"] == []
        assert len(m["sha256"]) == 64
        assert m["data_origin"] == "empirical_official"
        assert "sir.toscana.it" in m["url"]


def _all_14_ombrone_jsons_present() -> bool:
    manifests = list(OMBRONE_RAW_DIR.glob("p_TOS*.json.manifest.json")) + list(
        OMBRONE_RAW_DIR.glob("q_TOS*.json.manifest.json")
    )
    if len(manifests) != 14:
        return False
    return all((OMBRONE_RAW_DIR / m.name.removesuffix(".manifest.json")).is_file() for m in manifests)


@pytest.mark.skipif(
    not _all_14_ombrone_jsons_present(),
    reason="Real SIR Toscana raw JSON files are gitignored; executed locally (skipped in CI).",
)
def test_local_empirical_ombrone_b1_14_stations_and_multistation_regression() -> None:
    """Local regression: SHA-256 verifies & audits all 14 Ombrone JSONs + multi-station cross-checks."""
    rain_audits = {}
    for mpath in sorted(OMBRONE_RAW_DIR.glob("p_TOS*.json.manifest.json")):
        jpath = OMBRONE_RAW_DIR / mpath.name.removesuffix(".manifest.json")
        a = audit_sir_toscana_json_file(jpath, manifest_path=mpath)
        assert a.sha256_verification["json_verified_against_manifest"] is True
        assert a.variable_kind == SirVariableKind.PRECIPITATION_DAILY
        assert a.epistemic_class == "DIRECT_OBSERVATION"
        assert a.lifecycle_status.scientific_data_or_model_approved_global is False
        rain_audits[a.station_code] = a

    assert len(rain_audits) == 13

    # S. Fiora (TOS11000052): external basin -> retained in archive, never promoted to admissible
    sfiora = rain_audits["TOS11000052"]
    assert sfiora.inside_official_watershed is False
    assert sfiora.lifecycle_status.data_quality_status == DataQualityStatus.QUANTITATIVELY_AUDITED_WITH_RESERVATIONS

    # Pentolina (TOS11000080): 27 extremes >= 200 mm in flag P
    pentolina = rain_audits["TOS11000080"]
    assert pentolina.extreme_and_negative_screening["extremes_count"] == 27
    assert pentolina.extreme_and_negative_screening["extremes_by_flag"] == {"P": 27}

    # Sasso d'Ombrone (TOS01005791): OFFICIAL_DERIVED_PRODUCT, 7979 V, 53 @, 4 empty '', 0 zeros
    q_mpath = OMBRONE_RAW_DIR / "q_TOS01005791_sasso_dombrone.json.manifest.json"
    q_audit = audit_sir_toscana_json_file(
        OMBRONE_RAW_DIR / "q_TOS01005791_sasso_dombrone.json",
        manifest_path=q_mpath,
    )
    assert q_audit.sha256_verification["json_verified_against_manifest"] is True
    assert q_audit.variable_kind == SirVariableKind.DISCHARGE_DAILY
    assert q_audit.epistemic_class == "OFFICIAL_DERIVED_PRODUCT"
    assert q_audit.validated_V_days_in_window == 7979
    assert q_audit.explicit_missing_at_days_in_window == 53
    assert q_audit.unclassified_flag_counts == {"": 4}
    assert q_audit.numeric_zero_days_in_window == 0
    assert q_audit.temporal_coverage_status == SirCoverageVerdict.QUANTITATIVE_COVERAGE_ADMISSIBLE

    # Cross-check with multistation_diagnostics.py on the 12 internal gauges (excluding S. Fiora)
    internal_12 = [
        StationSeriesInput(
            station_id=a.station_code,
            station_name=a.station_name,
            network="SIR_Toscana",
            elevation_m=a.elevation_m,
            lon=a.coords_wgs84[0],
            lat=a.coords_wgs84[1],
            values={r.obs_date: r.value for r in a.normalized_window_observations if r.value is not None},
            unit=a.unit,
            is_controlled_test_fixture=False,
        )
        for code, a in sorted(rain_audits.items())
        if code != "TOS11000052"
    ]
    assert len(internal_12) == 12

    ext = screen_synoptic_rainfall_extremes(internal_12, threshold_mm=200.0)
    pent_isolated = [
        e
        for e in ext["events"]
        if e["station"] == "Pentolina"
        and e["synoptic_corroboration_flag"] == "ISOLATED_EXTREME_REQUIRES_METROLOGICAL_CHECK"
    ]
    assert len(pent_isolated) == 26

    clean_11 = [s for s in internal_12 if s.station_id != "TOS11000080"]
    spatial_11 = evaluate_spatial_rainfall_coherence(clean_11)
    assert spatial_11["dist_vs_pearson_r"] == pytest.approx(-0.8395, abs=1e-3)

    all_days = sorted({d for s in clean_11 for d in s.values})
    basin_rain = {
        d: sum(s.values[d] for s in clean_11 if d in s.values)
        / sum(1 for s in clean_11 if d in s.values)
        for d in all_days
        if sum(1 for s in clean_11 if d in s.values) >= 9
    }
    q_input = StationSeriesInput(
        station_id=q_audit.station_code,
        station_name=q_audit.station_name,
        network="SIR_Toscana",
        elevation_m=q_audit.elevation_m,
        lon=q_audit.coords_wgs84[0],
        lat=q_audit.coords_wgs84[1],
        values={r.obs_date: r.value for r in q_audit.normalized_window_observations if r.value is not None},
        unit=q_audit.unit,
        is_controlled_test_fixture=False,
    )
    ann = evaluate_annual_rain_vs_discharge(basin_rain, q_input, min_days_per_year=347)
    assert ann["complete_years_count"] == 21
    assert ann["excluded_incomplete_years"] == [2016]
    assert ann["pearson_r_annual_rain_vs_q"] == pytest.approx(0.8076, abs=1e-3)
