"""Unit and consistency tests for Gate 1.2 Linea B baseline (Ombrone B1 & Secchia B2)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
B1_REGISTRY = REPO_ROOT / "config" / "gate12_ombrone_station_history_registry.yaml"
LINEAB_DOC = REPO_ROOT / "docs" / "audits" / "PHASE1_LINEAB_B1_OMBRONE_AND_B2_SECCHIA_STATUS.md"
SIR_RAW_DIR = REPO_ROOT / "data" / "raw" / "phase1_itc_ombrone"
SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
MODEL_CONFIG_YAML = REPO_ROOT / "config" / "model_config.yaml"


def _strip_code(cell: str) -> str:
    return cell.strip().strip("*").strip("`").strip()


def _parse_section_table(markdown_text: str, heading_prefix: str) -> list[list[str]]:
    """Parse rows of the first Markdown table under a given heading."""
    lines = markdown_text.splitlines()
    in_section = False
    table_lines: list[str] = []
    seen = False
    for line in lines:
        if line.startswith(("## ", "### ")):
            if in_section:
                break
            if line.startswith(heading_prefix):
                in_section = True
            continue
        if not in_section:
            continue
        s = line.strip()
        if s.startswith("|") and s.endswith("|"):
            seen = True
            table_lines.append(s)
        elif seen:
            break
    assert len(table_lines) >= 3, f"Expected Markdown table under {heading_prefix!r}"
    return [[c.strip() for c in row.strip("|").split("|")] for row in table_lines[2:]]


def test_condition1_observed_anomalies_separated_from_unproven_causes() -> None:
    """Condition 1: Pentolina and S. Fiora use non-causal pending labels; Pettitt is screening-only."""
    raw = yaml.safe_load(B1_REGISTRY.read_text(encoding="utf-8"))
    stations = raw["stations"]

    assert stations["TOS11000080"]["series_verdict"] == "REJECTED_EXTREME_VALUES_PENDING_SENSOR_DIAGNOSTICS"
    assert stations["TOS11000052"]["series_verdict"] == "SUSPENDED_DUAL_ANOMALY_PENDING_SIR_CLARIFICATION"
    assert stations["TOS01002779"]["series_verdict"] == "PROVISIONAL_QUANTITATIVE_PASS_PENDING_SPIKE_AND_METADATA"
    assert (
        stations["TOS01005791"]["series_verdict"]
        == "PROVISIONAL_QUANTITATIVE_PASS_PENDING_RATING_CURVE_HISTORY"
    )
    assert (
        stations["TOS01005791"]["window_2004_2025"]["empty_flag_handling"]
        == "PRESERVE_AS_UNCLASSIFIED_OR_MISSING_NEVER_RECLASSIFY_AS_VALID"
    )

    for code, spec in stations.items():
        diag = spec["homogeneity_and_discontinuity_diagnostics"]
        for key, val in diag.items():
            if key.startswith("pettitt_") and isinstance(val, dict):
                assert val.get("role") == "screening_only", f"Missing screening_only on {code}.{key}"


def test_condition2_yaml_and_markdown_verdicts_and_gate_states_match_exactly() -> None:
    """Condition 2: YAML registry and Markdown doc report identical gate states, 14 verdicts, and table."""
    raw = yaml.safe_load(B1_REGISTRY.read_text(encoding="utf-8"))
    text = LINEAB_DOC.read_text(encoding="utf-8")

    # 1. Three-tier gate states match in Section 1 table
    sec1_rows = _parse_section_table(text, "## 1.")
    assert len(sec1_rows) == 2

    omb_row = sec1_rows[0]
    sec_row = sec1_rows[1]
    omb_yaml = raw["gate12_three_tier_status"]["ombrone_b1"]
    sec_yaml = raw["gate12_three_tier_status"]["secchia_b2"]

    assert (_strip_code(omb_row[2]).startswith("true")) is omb_yaml["ACQUISITION_COMPLETE"] is True
    assert (_strip_code(omb_row[3]).startswith("true")) is omb_yaml["SERIES_QUALITY_AUDITED"] is True
    assert (_strip_code(omb_row[4]).startswith("false")) is (not omb_yaml["STATION_METADATA_VALIDATED"]) is True

    assert (_strip_code(sec_row[2]).startswith("false")) is (not sec_yaml["ACQUISITION_COMPLETE"]) is True
    assert (_strip_code(sec_row[3]).startswith("false")) is (not sec_yaml["SERIES_QUALITY_AUDITED"]) is True
    assert (_strip_code(sec_row[4]).startswith("false")) is (not sec_yaml["STATION_METADATA_VALIDATED"]) is True

    # 2. All 14 Ombrone station verdicts, names, and raw elevations match 1-to-1 in Section 2.4 table
    sec24_rows = _parse_section_table(text, "### 2.4")
    assert len(sec24_rows) == 14
    doc_verdicts = {_strip_code(r[0]): _strip_code(r[7]) for r in sec24_rows}
    yaml_verdicts = {code: spec["series_verdict"] for code, spec in raw["stations"].items()}
    assert doc_verdicts == yaml_verdicts

    for row in sec24_rows:
        code = _strip_code(row[0])
        spec = raw["stations"][code]
        assert _strip_code(row[1]) == spec["station_name"]
        assert _strip_code(row[3]) == spec["elevation_raw"]

    # 3. Exact 7-row evidence availability table present in Section 2.2
    sec22_rows = _parse_section_table(text, "### 2.2")
    assert len(sec22_rows) == 7
    assert raw["absence_of_public_documentation_is_not_proof_of_absence_of_events_or_changes"] is True


def test_condition3_negative_invariants_and_sir_public_doc_evidences() -> None:
    """Condition 3: enforce negative invariants, SIR public manifests, datum diff, ex-ARSIA, S. Fiora."""
    raw = yaml.safe_load(B1_REGISTRY.read_text(encoding="utf-8"))
    sources = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"]
    model_cfg = yaml.safe_load(MODEL_CONFIG_YAML.read_text(encoding="utf-8"))

    # Global scientific non-promotion
    assert sum(1 for s in sources.values() if s.get("dataset_verified") is True) == 0
    assert model_cfg["scientific_data_or_model_approved"] is False

    # Explicit negative invariants all False
    neg = raw["negative_invariants"]
    for key in (
        "allow_automatic_P_to_V_promotion",
        "allow_empty_flag_reclassification_as_valid",
        "allow_level_to_discharge_conversion_without_rating_curve",
        "allow_suspended_or_rejected_series_promotion_to_pass",
        "allow_simnpr_idrost_unverified_merge",
        "allow_2025_rating_curve_backdating_to_2004_2024",
        "allow_parallel_gauge_zero_station_equivalence_without_datum_audit",
        "allow_ex_arsia_origin_as_proof_of_P_flag_cause",
    ):
        assert neg[key] is False, f"Negative invariant {key!r} must remain False"

    # Both newly acquired SIR public documents exist as committed manifests and match registry SHA/size
    for doc_key, doc_spec in raw["acquired_public_sir_metadata_documents"].items():
        mpath = REPO_ROOT / doc_spec["manifest"]
        assert mpath.is_file(), f"Missing SIR public doc manifest for {doc_key}: {doc_spec['manifest']}"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        assert mdata["sha256"] == doc_spec["sha256"]
        assert mdata["size_bytes"] == doc_spec["size_bytes"]
        assert mdata["url"] == doc_spec["url"]
        assert mdata["source_host"] == "www.sir.toscana.it"

    assert raw["acquired_public_sir_metadata_documents"]["idro_curve_TOS01005791_csv"][
        "backdating_to_2004_2024_allowed"
    ] is False

    # Zero idrometrico 22 cm discontinuity & non-equivalence of parallel stations
    zi = raw["portal_inspection_evidences"]["zero_idrometrico_discontinuity"]
    assert zi["TOS01005791_gauge_zero_mslm"] == 54.46
    assert zi["TOS10005790_traditional_gauge_zero_mslm"] == 54.68
    assert zi["TOS03005792_siap_gauge_zero_mslm"] == 54.68
    assert zi["datum_difference_m"] == 0.22
    assert zi["automatically_equivalent"] is False

    # Ex-ARSIA origin does not prove P-flag cause
    assert raw["portal_inspection_evidences"]["ex_arsia_integration_dgr_857_2010"]["proves_P_flag_cause"] is False

    # S. Fiora excluded from internal group, retained in archive as external Bacino Fiora observation
    sf = raw["stations"]["TOS11000052"]
    assert sf["sir_official_basin"] == "Fiora"
    assert sf["basin_membership_class"] == "EXTERNAL_BASIN_FIORA_RETAINED_IN_ARCHIVE"
    assert sf["inside_official_watershed"] is False

    # Secchia B2 variable separation
    b2_vars = raw["gate12_three_tier_status"]["secchia_b2"]["dext3r_variable_contracts"]
    assert b2_vars["discharge_daily"]["variable_id"] == "0,0,86400/1,-,-,-/B13226"
    assert b2_vars["precipitation_daily"]["variable_id"] == "1,0,86400/1,-,-,-/B13011"
    assert b2_vars["water_level"]["variable_id"] == "254,0,0/1,-,-,-/B13215"
    assert b2_vars["water_level"]["convertible_to_discharge_without_rating_curve"] is False
    assert b2_vars["precipitation_daily"]["merge_simnpr_and_idrost_allowed"] is False

    # Negative check: zero series promoted to VALIDATED or unconditional PASS
    suspended_or_rejected = {"TOS11000080", "TOS11000052", "TOS11000015", "TOS11000067"}
    for code, spec in raw["stations"].items():
        mpath = REPO_ROOT / spec["manifest"]
        assert mpath.is_file(), f"Missing manifest for {code}: {spec['manifest']}"
        verdict = spec["series_verdict"]
        assert verdict not in {"VALIDATED", "PASS"}
        if code in suspended_or_rejected:
            assert "PASS" not in verdict, f"Suspended/rejected series {code} must never have PASS: {verdict}"
        assert spec["historical_metadata_status"]["relocations_history"] == "AWAITING_SIR_TOSCANA_RESPONSE"


def test_condition4_exploratory_script_exclusion_explicitly_disclosed() -> None:
    """Condition 4: exploratory scratch scripts excluded from commit must be transparently disclosed."""
    raw = yaml.safe_load(B1_REGISTRY.read_text(encoding="utf-8"))
    text = LINEAB_DOC.read_text(encoding="utf-8")

    disc = raw["reproducibility_and_tooling_disclosure"]
    assert disc["exploratory_diagnostics_status"] == "NOT_YET_CONSOLIDATED_IN_VERSIONED_CLI"
    assert "audit_b2_secchia_catalog_and_b1_spikes.py" in text
    assert "diagnose_b1_ombrone.py" in text
    assert "963dedd" in text
    assert "37ed81e" in text
    assert "fb5b349" in text


def test_programmatic_metadata_reconciliation_against_all_14_raw_jsons() -> None:
    """Verify ID, name, comune, provincia, quota, and untransformed coords match all 14 raw JSONs."""
    raw_jsons = [
        p
        for p in sorted(SIR_RAW_DIR.glob("*.json"))
        if (p.name.startswith("p_TOS") or p.name.startswith("q_TOS"))
        and not p.name.endswith(".manifest.json")
    ]
    if not raw_jsons:
        pytest.skip("Raw SIR JSON files absent on metadata-only CI runner; verified locally on disk.")

    reg = yaml.safe_load(B1_REGISTRY.read_text(encoding="utf-8"))
    stations = reg["stations"]

    assert len(raw_jsons) == 14
    assert len(stations) == 14

    seen_codes: set[str] = set()
    for jpath in raw_jsons:
        payload = json.loads(jpath.read_text(encoding="utf-8"))
        props = payload["properties"]
        code = str(props["Codice"])
        assert code not in seen_codes, f"Duplicate raw JSON for station code {code}"
        seen_codes.add(code)
        assert code in stations, f"Station {code} missing from registry"

        spec = stations[code]
        assert spec["station_code"] == code
        assert spec["station_name"] == str(props["Nome"])
        assert spec["comune"] == str(props["Comune"])
        assert spec["provincia"] == str(props["Provincia"])
        assert spec["elevation_raw"] == str(props["Quota"])
        m = re.search(r"-?\d+(?:[.,]\d+)?", str(props["Quota"]))
        assert m is not None
        assert spec["elevation_mslm"] == float(m.group(0).replace(",", "."))
        # Original untransformed coordinates exact equality (no CRS conversion during reconciliation)
        expected_coords = [
            float(payload["geometry"]["coordinates"][0]),
            float(payload["geometry"]["coordinates"][1]),
        ]
        assert spec["coords_original_json"] == expected_coords
        assert spec["native_coords_crs"] == "EPSG:4326"
        assert spec["sir_tipo_dati"] == str(props["TipoDati"])
        assert spec["unit"] == str(props["UnitaMisura"])

    assert seen_codes == set(stations.keys())
