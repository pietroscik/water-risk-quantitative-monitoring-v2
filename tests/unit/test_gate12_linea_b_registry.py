"""Unit and consistency tests for Gate 1.2 Linea B baseline (Ombrone B1 & Secchia B2)."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
B1_REGISTRY = REPO_ROOT / "config" / "gate12_ombrone_station_history_registry.yaml"
LINEAB_DOC = REPO_ROOT / "docs" / "audits" / "PHASE1_LINEAB_B1_OMBRONE_AND_B2_SECCHIA_STATUS.md"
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

    # Non-causal pending verdicts
    assert stations["TOS11000080"]["series_verdict"] == "REJECTED_EXTREME_VALUES_PENDING_SENSOR_DIAGNOSTICS"
    assert stations["TOS11000052"]["series_verdict"] == "SUSPENDED_DUAL_ANOMALY_PENDING_SIR_CLARIFICATION"
    assert stations["TOS01002779"]["series_verdict"] == "PROVISIONAL_QUANTITATIVE_PASS_PENDING_SPIKE_AND_METADATA"
    assert (
        stations["TOS01005791"]["series_verdict"]
        == "PROVISIONAL_QUANTITATIVE_PASS_PENDING_RATING_CURVE_HISTORY"
    )

    # Sasso d'Ombrone empty TipoValore preserved as unclassified/missing
    assert (
        stations["TOS01005791"]["window_2004_2025"]["empty_flag_handling"]
        == "PRESERVE_AS_UNCLASSIFIED_OR_MISSING_NEVER_RECLASSIFY_AS_VALID"
    )

    # Every Pettitt diagnostic explicitly marked as screening_only
    for code, spec in stations.items():
        diag = spec["homogeneity_and_discontinuity_diagnostics"]
        for key, val in diag.items():
            if key.startswith("pettitt_") and isinstance(val, dict):
                assert val.get("role") == "screening_only", f"Missing screening_only on {code}.{key}"


def test_condition2_yaml_and_markdown_verdicts_and_gate_states_match_exactly() -> None:
    """Condition 2: YAML registry and Markdown doc report identical gate states and 14 verdicts."""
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

    # 2. All 14 Ombrone station verdicts match 1-to-1 in Section 2.2 table
    sec22_rows = _parse_section_table(text, "### 2.2")
    assert len(sec22_rows) == 14
    doc_verdicts = {_strip_code(r[0]): _strip_code(r[7]) for r in sec22_rows}
    yaml_verdicts = {code: spec["series_verdict"] for code, spec in raw["stations"].items()}
    assert doc_verdicts == yaml_verdicts


def test_condition3_negative_invariants_block_p_to_v_level_to_q_and_suspended_pass() -> None:
    """Condition 3: enforce negative conditions across flags, variables, and suspended series."""
    raw = yaml.safe_load(B1_REGISTRY.read_text(encoding="utf-8"))
    sources = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"]
    model_cfg = yaml.safe_load(MODEL_CONFIG_YAML.read_text(encoding="utf-8"))

    # Global scientific non-promotion
    assert sum(1 for s in sources.values() if s.get("dataset_verified") is True) == 0
    assert model_cfg["scientific_data_or_model_approved"] is False

    # Explicit negative invariants all False
    neg = raw["negative_invariants"]
    assert neg["allow_automatic_P_to_V_promotion"] is False
    assert neg["allow_empty_flag_reclassification_as_valid"] is False
    assert neg["allow_level_to_discharge_conversion_without_rating_curve"] is False
    assert neg["allow_suspended_or_rejected_series_promotion_to_pass"] is False
    assert neg["allow_simnpr_idrost_unverified_merge"] is False

    # Secchia B2 variable separation: level never convertible to discharge; simnpr/idrost never auto-merged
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
        # Every station still awaits SIR historical metadata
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
