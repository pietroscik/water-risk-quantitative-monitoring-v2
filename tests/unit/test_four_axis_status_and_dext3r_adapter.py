"""Unit and controlled-test suites for 4-axis governance, Secchia catalog, Dext3r adapter, and Gate 1.2 auditor."""

from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from water_risk.acquisition.arpae_dext3r_adapter import (
    DEFAULT_SECCHIA_CATALOG_PATH,
    Dext3rContractError,
    Dext3rVariableKind,
    assert_not_water_level_as_discharge,
    assert_simnpr_and_idrost_not_merged,
    audit_dext3r_csv_file,
    load_secchia_target_station_index,
)
from water_risk.validation.dataset_status import (
    DataAcquisitionStatus,
    DataQualityStatus,
    DatasetGovernanceStatus,
    DatasetLifecycleStatus,
    GovernanceStatusError,
    ModelApprovalStatus,
    ModelGovernanceStatus,
    ScientificUseStatus,
)
from water_risk.validation.hydrometeo_diagnostics import (
    DailyObservation,
    compare_network_overlap,
    compute_daily_gap_metrics,
    pettitt_change_point_screening,
    screen_extreme_daily_values,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE12_SCRIPT = REPO_ROOT / "scripts" / "phase1_audit_gate12_hydrometeo.py"


def _load_gate12_module():
    spec = importlib.util.spec_from_file_location("phase1_audit_gate12_mod", GATE12_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_four_axis_transitions_separate_dataset_and_model_governance() -> None:
    """Test all allowed and forbidden transitions across DatasetGovernanceStatus and ModelGovernanceStatus."""
    # 1. SHA-256 verified does NOT imply quality (can remain UNAUDITED)
    ds_acq_only = DatasetGovernanceStatus(
        dataset_subject_id="raw_verified_only",
        data_acquisition_status=DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED,
        data_quality_status=DataQualityStatus.UNAUDITED,
        scientific_use_status=ScientificUseStatus.DIAGNOSTIC_AND_INVENTORY_ONLY,
    )
    assert ds_acq_only.data_quality_status == DataQualityStatus.UNAUDITED

    # 2. Quantitative admissibility does NOT imply metrological validation or calibration authorization
    with pytest.raises(GovernanceStatusError):
        DatasetGovernanceStatus(
            dataset_subject_id="quant_not_metrological",
            data_acquisition_status=DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED,
            data_quality_status=DataQualityStatus.QUANTITATIVELY_AUDITED_ADMISSIBLE,
            scientific_use_status=ScientificUseStatus.CALIBRATION_AUTHORIZED,
            authorized_use_scope="fluvial_frequency_fit",
            explicit_scientific_authorization_ref="AUTH-001",
        )

    # 3. Metrological validation ALONE does NOT auto-grant CALIBRATION_AUTHORIZED (requires scope + ref)
    with pytest.raises(GovernanceStatusError):
        DatasetGovernanceStatus(
            dataset_subject_id="metrological_without_scope",
            data_acquisition_status=DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED,
            data_quality_status=DataQualityStatus.METROLOGICALLY_VALIDATED,
            scientific_use_status=ScientificUseStatus.CALIBRATION_AUTHORIZED,
            authorized_use_scope=None,
            explicit_scientific_authorization_ref="AUTH-001",
        )
    with pytest.raises(GovernanceStatusError):
        DatasetGovernanceStatus(
            dataset_subject_id="metrological_without_auth_ref",
            data_acquisition_status=DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED,
            data_quality_status=DataQualityStatus.METROLOGICALLY_VALIDATED,
            scientific_use_status=ScientificUseStatus.CALIBRATION_AUTHORIZED,
            authorized_use_scope="fluvial_frequency_fit",
            explicit_scientific_authorization_ref="",
        )

    # 4. Valid explicit dataset scientific authorization still does NOT auto-approve a model
    ds_cal_auth = DatasetGovernanceStatus(
        dataset_subject_id="validated_with_explicit_auth",
        data_acquisition_status=DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED,
        data_quality_status=DataQualityStatus.METROLOGICALLY_VALIDATED,
        scientific_use_status=ScientificUseStatus.CALIBRATION_AUTHORIZED,
        authorized_use_scope="pilot_secchia_daily_discharge_extremes",
        explicit_scientific_authorization_ref="GATE12_SIGN_OFF_DEMO",
    )
    # Model approval fails without global flag
    with pytest.raises(GovernanceStatusError):
        ModelGovernanceStatus(
            model_id="gev_discharge_v1",
            input_dataset_governance=ds_cal_auth,
            model_approval_status=ModelApprovalStatus.EMPIRICAL_VALIDATED_APPROVED,
            scientific_data_or_model_approved_global=False,
            explicit_model_approval_ref="MODEL_APPROVAL_001",
        )
    # Model approval fails without explicit model approval ref even when global flag is True
    with pytest.raises(GovernanceStatusError):
        ModelGovernanceStatus(
            model_id="gev_discharge_v1",
            input_dataset_governance=ds_cal_auth,
            model_approval_status=ModelApprovalStatus.EMPIRICAL_VALIDATED_APPROVED,
            scientific_data_or_model_approved_global=True,
            explicit_model_approval_ref=None,
        )
    # Allowed only when ALL dataset + model + global gates are explicitly satisfied
    approved_model = ModelGovernanceStatus(
        model_id="gev_discharge_v1",
        input_dataset_governance=ds_cal_auth,
        model_approval_status=ModelApprovalStatus.EMPIRICAL_VALIDATED_APPROVED,
        scientific_data_or_model_approved_global=True,
        explicit_model_approval_ref="MODEL_APPROVAL_001",
    )
    assert approved_model.model_approval_status == ModelApprovalStatus.EMPIRICAL_VALIDATED_APPROVED

    # 5. Rejected / suspended / catalog-only / synthetic negative transitions
    with pytest.raises(GovernanceStatusError):
        DatasetGovernanceStatus(
            dataset_subject_id="catalog_only",
            data_acquisition_status=DataAcquisitionStatus.CATALOG_ONLY,
            data_quality_status=DataQualityStatus.QUANTITATIVELY_AUDITED_ADMISSIBLE,
            scientific_use_status=ScientificUseStatus.PROHIBITED,
        )
    for bad_q in (DataQualityStatus.REJECTED_ANOMALOUS, DataQualityStatus.SUSPENDED_PENDING_METADATA):
        with pytest.raises(GovernanceStatusError):
            DatasetGovernanceStatus(
                dataset_subject_id="blocked_series",
                data_acquisition_status=DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED,
                data_quality_status=bad_q,
                scientific_use_status=ScientificUseStatus.RESTRICTED_EMPIRICAL_WITH_CAVEATS,
            )
    with pytest.raises(GovernanceStatusError):
        DatasetLifecycleStatus(
            subject_id="synthetic_fixture",
            data_acquisition_status=DataAcquisitionStatus.SYNTHETIC_CONTROLLED_TEST_FIXTURE,
            data_quality_status=DataQualityStatus.UNAUDITED,
            scientific_use_status=ScientificUseStatus.CONTROLLED_SOFTWARE_TEST_ONLY,
            model_approval_status=ModelApprovalStatus.EMPIRICAL_DIAGNOSTIC_UNAPPROVED,
        )


def test_secchia_catalog_inclusion_criteria_and_negative_geographic_exclusion() -> None:
    """Verify all 73 Secchia series declare exact inclusion criteria and exclude non-Secchia stations."""
    assert DEFAULT_SECCHIA_CATALOG_PATH.is_file()
    raw = yaml.safe_load(DEFAULT_SECCHIA_CATALOG_PATH.read_text(encoding="utf-8"))

    assert raw["four_axis_lifecycle_status"]["DATA_ACQUISITION_STATUS"] == "CATALOG_ONLY"
    assert raw["generator_script"] == "scripts/phase1_build_secchia_dext3r_catalog.py"
    assert (REPO_ROOT / raw["generator_script"]).is_file()
    assert raw["governance_rules"]["allow_level_to_discharge_conversion_without_rating_curve"] is False
    assert raw["governance_rules"]["allow_simnpr_idrost_merge_without_overlap_audit"] is False
    for rel_m in raw["source_catalog_manifests"]:
        assert (REPO_ROOT / rel_m).is_file()

    expected_criterion = "POINT_IN_OFFICIAL_ADBPO_SECCHIA_POLYGON_AND_CATALOG_BASIN_TAG_SECCHIA"
    total_series = 0
    for section in (
        "discharge_daily_B13226",
        "precipitation_daily_B13011_simnpr",
        "precipitation_daily_B13011_idrost",
        "water_level_B13215_NOT_DISCHARGE",
    ):
        for entry in raw[section]:
            total_series += 1
            assert entry["inside_official_adbpo_secchia_polygon"] is True
            assert entry["catalog_basin_tag_matches_secchia"] is True
            assert entry["spatial_check_crs"] == "EPSG:3035"
            assert entry["inclusion_criterion"] == expected_criterion

    assert total_series == 73
    assert raw["counts"] == {
        "discharge_daily_B13226_idrtl9": 11,
        "precipitation_daily_B13011_simnpr": 15,
        "precipitation_daily_B13011_idrost": 15,
        "water_level_B13215_reference_only": 32,
    }

    # Negative geographic check: Crostolo station ('Tassone a Bagnolo', fidupo) is NOT in catalog
    idx = load_secchia_target_station_index()
    catalog_sids = {sid for (sid, _vid) in idx}
    assert "-/1065250,4477222/fidupo" not in catalog_sids
    assert "-/1065365,4443329/idrtl9" in catalog_sids

    # Precipitation archives remain distinct lists even on shared localities (e.g., Baiso)
    simnpr_names = {e["station_name"] for e in raw["precipitation_daily_B13011_simnpr"]}
    idrost_names = {e["station_name"] for e in raw["precipitation_daily_B13011_idrost"]}
    assert "Baiso" in simnpr_names and "Baiso" in idrost_names
    simnpr_ids = {e["station_id"] for e in raw["precipitation_daily_B13011_simnpr"]}
    idrost_ids = {e["station_id"] for e in raw["precipitation_daily_B13011_idrost"]}
    assert simnpr_ids.isdisjoint(idrost_ids)


def test_dext3r_adapter_schema_identity_zero_vs_missing_and_rejections(tmp_path: Path) -> None:
    """Verify Dext3r adapter enforces schema, catalog identity, zero!=missing, and blocks external/wrong CSVs."""
    # 1. Water level B13215 blocked as discharge without documented rating curve
    with pytest.raises(Dext3rContractError):
        assert_not_water_level_as_discharge(
            Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE, station_label="Ponte Bacchello"
        )
    # Allowed only when a documented rating-curve reference is explicitly passed
    assert_not_water_level_as_discharge(
        Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE,
        station_label="Ponte Bacchello",
        documented_rating_curve_ref="ARPAE_RC_PONTE_BACCHELLO_2024",
    )

    # 2. Controlled valid Lugo CSV testing: numeric 0.0 vs missing sentinel vs unvalidated vs out-of-window vs dup
    csv_q = tmp_path / "dext3r_secchia_B13226_lugo_test.csv"
    csv_q.write_text(
        (
            "# Controlled synthetic test fixture (non-empirical)\n"
            "station_id;network;variable;unit;date;value;flag\n"
            "-/1065365,4443329/idrtl9;idrtl9;0,0,86400/1,-,-,-/B13226;M**3/S;2019-12-31;9,00;V\n"
            "-/1065365,4443329/idrtl9;idrtl9;0,0,86400/1,-,-,-/B13226;M**3/S;2020-01-01;0,0;V\n"
            "-/1065365,4443329/idrtl9;idrtl9;0,0,86400/1,-,-,-/B13226;M**3/S;2020-01-02;14,10;V\n"
            "-/1065365,4443329/idrtl9;idrtl9;0,0,86400/1,-,-,-/B13226;M**3/S;2020-01-02;14,10;V\n"
            "-/1065365,4443329/idrtl9;idrtl9;0,0,86400/1,-,-,-/B13226;M**3/S;2020-01-03;-9999;@\n"
            "-/1065365,4443329/idrtl9;idrtl9;0,0,86400/1,-,-,-/B13226;M**3/S;2020-01-04;15,80;P\n"
        ),
        encoding="utf-8",
    )
    audit = audit_dext3r_csv_file(
        csv_q,
        window_start=date(2020, 1, 1),
        window_end=date(2020, 1, 5),
        is_controlled_test_fixture=True,
    )
    assert audit.variable_kind == Dext3rVariableKind.DISCHARGE_DAILY
    assert audit.out_of_window_rows_count == 1
    assert audit.duplicate_dates_count == 1
    assert audit.numeric_zero_days_in_window == 1  # 0.0 is valid numeric zero, NOT missing!
    assert audit.missing_sentinel_or_null_rows_in_window == 1  # -9999 NOT coerced to 0.0!
    assert audit.validated_flag_days_in_window == 2
    assert audit.unvalidated_flag_days_in_window == 1  # P-flag kept distinct from V
    assert audit.gap_metrics_2004_2025["valid_days_in_window"] == 3
    assert audit.lifecycle_status.model_approval_status == ModelApprovalStatus.CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL

    # 3. Reject formally valid CSV belonging to an EXTERNAL (non-Secchia) station
    csv_ext = tmp_path / "dext3r_external_station.csv"
    csv_ext.write_text(
        (
            "station_id;network;variable;unit;date;value;flag\n"
            "-/1065250,4477222/fidupo;fidupo;0,0,86400/1,-,-,-/B13226;M**3/S;2020-01-01;5,2;V\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(Dext3rContractError, match="NOT in the official AdBPo Secchia target catalog"):
        audit_dext3r_csv_file(csv_ext, is_controlled_test_fixture=True)

    # 4. Reject CSV missing required identity/unit schema columns
    csv_bad_schema = tmp_path / "dext3r_bad_schema.csv"
    csv_bad_schema.write_text("date;value\n2020-01-01;12.0\n", encoding="utf-8")
    with pytest.raises(Dext3rContractError, match="missing required columns"):
        audit_dext3r_csv_file(csv_bad_schema, is_controlled_test_fixture=True)

    # 5. Reject CSV with unit mismatch (B13226 discharge claiming unit M)
    csv_bad_unit = tmp_path / "dext3r_bad_unit.csv"
    csv_bad_unit.write_text(
        (
            "station_id;network;variable;unit;date;value;flag\n"
            "-/1065365,4443329/idrtl9;idrtl9;0,0,86400/1,-,-,-/B13226;M;2020-01-01;1,25;V\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(Dext3rContractError, match="Unit mismatch"):
        audit_dext3r_csv_file(csv_bad_unit, is_controlled_test_fixture=True)

    # 6. Reject CSV whose variable contradicts catalog entry for that station
    csv_wrong_var = tmp_path / "dext3r_wrong_var.csv"
    csv_wrong_var.write_text(
        (
            "station_id;network;variable;unit;date;value;flag\n"
            "-/1065365,4443329/idrtl9;idrtl9;1,0,86400/1,-,-,-/B13011;KG/M**2;2020-01-01;5,0;V\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(Dext3rContractError, match="NOT for declared variable"):
        audit_dext3r_csv_file(csv_wrong_var, is_controlled_test_fixture=True)

    # 7. Reject CSV mixing simnpr + idrost precipitation networks
    assert_simnpr_and_idrost_not_merged({"simnpr"})
    with pytest.raises(Dext3rContractError):
        assert_simnpr_and_idrost_not_merged({"simnpr", "idrost"})
    csv_mixed = tmp_path / "dext3r_secchia_B13011_mixed_networks.csv"
    csv_mixed.write_text(
        (
            "station_id;network;variable;unit;date;value;flag\n"
            "-/1060571,4449907/simnpr;simnpr;1,0,86400/1,-,-,-/B13011;KG/M**2;2020-01-01;5.2;P\n"
            "-/1060570,4449907/idrost;idrost;1,0,86400/1,-,-,-/B13011;KG/M**2;2020-01-01;5.0;V\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(Dext3rContractError, match="simnpr"):
        audit_dext3r_csv_file(csv_mixed, is_controlled_test_fixture=True)


def test_gate12_auditor_station_metadata_validated_is_strictly_fail_closed(tmp_path: Path) -> None:
    """Control D: missing, unreadable, malformed, or non-boolean registry must always fail closed to False."""
    mod = _load_gate12_module()

    # 1. Missing file -> False
    val, status = mod._read_ombrone_station_metadata_validated(tmp_path / "does_not_exist.yaml")
    assert val is False and status == "FAIL_CLOSED_REGISTRY_MISSING"

    # 2. Malformed YAML syntax -> False
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("gate12_three_tier_status: [unclosed\n", encoding="utf-8")
    val, status = mod._read_ombrone_station_metadata_validated(bad_yaml)
    assert val is False and status == "FAIL_CLOSED_REGISTRY_READ_OR_YAML_ERROR"

    # 3. Non-boolean string 'true' or 'false' -> False (never truthy-coerced!)
    str_flag = tmp_path / "str_flag.yaml"
    str_flag.write_text(
        "gate12_three_tier_status:\n  ombrone_b1:\n    STATION_METADATA_VALIDATED: 'true'\n",
        encoding="utf-8",
    )
    val, status = mod._read_ombrone_station_metadata_validated(str_flag)
    assert val is False and status == "FAIL_CLOSED_REGISTRY_NON_BOOLEAN_FLAG"

    # 4. Real repository B1 registry -> False with READ_OK (even with 2 public files in sir_metadata/)
    val, status = mod._read_ombrone_station_metadata_validated(mod.B1_REGISTRY_YAML)
    assert val is False and status == "READ_OK"


def test_linea_c_diagnostics_screening_pettitt_extremes_and_overlap_no_merge() -> None:
    """Verify deterministic gap metrics, Pettitt screening_only tag, extreme screening, and overlap audit."""
    start = date(2020, 1, 1)
    end = date(2020, 3, 31)
    valid = {
        start + timedelta(days=i)
        for i in range((end - start).days + 1)
        if not (10 <= i < 45)
    }
    gaps = compute_daily_gap_metrics(valid, window_start=start, window_end=end)
    assert gaps["max_gap_days"] == 35
    assert gaps["inactivity_spells_count"] == 1

    years = list(range(2004, 2024))
    values = [1200.0] * 10 + [600.0] * 10
    pet = pettitt_change_point_screening(values, years)
    assert pet["role"] == "screening_only"
    assert pet["flagged_for_metadata_review"] is True
    assert pet["change_year_start_new_regime"] == 2014
    assert "NON costituisce" in pet["methodological_caveat"]

    obs = [
        DailyObservation(date(2020, 1, 1), 12.0, "V", "mm"),
        DailyObservation(date(2020, 1, 2), 348.6, "P", "mm"),
        DailyObservation(date(2020, 1, 3), -1.5, "P", "mm"),
        DailyObservation(date(2020, 1, 4), 4.0, "", "mm"),
    ]
    scr = screen_extreme_daily_values(obs, high_threshold=200.0)
    assert scr["extremes_count"] == 1
    assert scr["extremes"][0]["raw_flag"] == "P"
    assert scr["negatives_count"] == 1
    assert scr["unclassified_empty_flags_count"] == 1

    sa = {date(2020, 1, 1): 10.0, date(2020, 1, 2): 0.0, date(2020, 1, 3): 25.0}
    sb = {date(2020, 1, 1): 10.0, date(2020, 1, 2): 0.2, date(2020, 1, 3): 24.0, date(2020, 1, 4): 5.0}
    ov = compare_network_overlap(sa, sb, label_a="simnpr", label_b="idrost")
    assert ov["overlap_days"] == 3
    assert ov["only_in_b_days"] == 1
    assert ov["merge_performed"] is False
    assert ov["mae"] == pytest.approx(0.4, abs=1e-4)
