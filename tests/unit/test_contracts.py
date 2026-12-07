"""Unit stress tests for v2.0 governance, epistemic non-promotion, crosswalks, and coverage gates."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from water_risk.contracts import (
    CoverageReport,
    CoverageThresholds,
    CrosswalkConservationError,
    CrosswalkWeightBasis,
    CrosswalkWeightRow,
    EpistemicClass,
    EpistemicPromotionError,
    ExplicitMissingState,
    GeographicHierarchyRelation,
    GovernanceViolationError,
    HazardClassificationStage,
    HydrometeoAdmissibilityCriteria,
    HydrometeoNetworkAssessment,
    HydrometeoVariableType,
    InsufficientCoverageError,
    MaupDimension,
    MissingReasonCode,
    PublicationScope,
    UnvalidatedDriverError,
    ValidationStatus,
    VariableNature,
    assert_drivers_validated_for_aggregation,
    assert_extensive_conservation,
    assert_intensive_bounds_preserved,
    decompose_cumulative_flood_to_mutually_exclusive_shares,
    evaluate_maup_sensitivity,
    propagate_epistemic_class,
    validate_crosswalk_physical_support,
    validate_crosswalk_weights,
    validate_cumulative_flood_hazard_hierarchy,
    validate_geographic_hierarchy_relations,
    validate_mutually_exclusive_hazard_shares,
    validate_mutually_exclusive_landslide_areas,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MODEL_CONFIG_PATH = REPO_ROOT / "config" / "model_config.yaml"


def test_coverage_thresholds_load_from_model_config_yaml() -> None:
    nat = CoverageThresholds.from_yaml_config(MODEL_CONFIG_PATH, "national_publication")
    pilot = CoverageThresholds.from_yaml_config(MODEL_CONFIG_PATH, "pilot_validation")
    assert nat.min_lau_covered_pct == 95.0
    assert nat.min_population_covered_pct == 98.0
    assert nat.min_districts_covered_count == 7
    assert nat.min_climatological_years == 30
    assert pilot.min_lau_covered_pct == 98.0
    assert pilot.min_districts_covered_count == 2


def test_coverage_report_rejects_invalid_physical_ranges() -> None:
    with pytest.raises(GovernanceViolationError):
        CoverageReport(PublicationScope.NATIONAL, "fluvial_flood", 105.0, 99.0, 7, 30)
    with pytest.raises(GovernanceViolationError):
        CoverageReport(PublicationScope.NATIONAL, "fluvial_flood", -1.0, 99.0, 7, 30)
    with pytest.raises(GovernanceViolationError):
        CoverageReport(PublicationScope.NATIONAL, "fluvial_flood", math.nan, 99.0, 7, 30)
    with pytest.raises(GovernanceViolationError):
        CoverageReport(PublicationScope.NATIONAL, "fluvial_flood", 98.0, 99.0, 8, 30)
    with pytest.raises(GovernanceViolationError):
        CoverageReport(PublicationScope.NATIONAL, "fluvial_flood", 98.0, 99.0, 7, -2)


def test_national_and_pilot_coverage_gates() -> None:
    nat_limits = CoverageThresholds.from_yaml_config(MODEL_CONFIG_PATH, "national_publication")
    pilot_limits = CoverageThresholds.from_yaml_config(MODEL_CONFIG_PATH, "pilot_validation")

    ok_nat = CoverageReport(PublicationScope.NATIONAL, "fluvial_flood", 97.4, 99.1, 7, 35)
    ok_nat.assert_national_publishable(nat_limits)

    incomplete_nat = CoverageReport(
        scope=PublicationScope.NATIONAL,
        driver_id="hydrological_drought",
        lau_covered_pct=96.0,
        population_covered_pct=98.5,
        districts_covered_count=5,
        temporal_years_covered=18,
        missing_states=(
            ExplicitMissingState(
                source_id="HAZ_HYDRO_ARPA_ISPRA",
                reason_code=MissingReasonCode.SPATIAL_GAP,
                affected_units=("ITG", "ITH"),
                detail="Hydrometric series not yet acquired for insular districts.",
            ),
        ),
    )
    with pytest.raises(InsufficientCoverageError):
        incomplete_nat.assert_national_publishable(nat_limits)

    ok_pilot = CoverageReport(PublicationScope.PILOT, "fluvial_flood", 99.0, 99.5, 2, 25)
    ok_pilot.assert_pilot_validatable(pilot_limits)
    with pytest.raises(InsufficientCoverageError):
        ok_pilot.assert_national_publishable(nat_limits)


def test_epistemic_non_promotion_enforces_5_level_monotonicity() -> None:
    # Valid: output class equal to or weaker than weakest input
    assert (
        propagate_epistemic_class(
            [EpistemicClass.DIRECT_OBSERVATION, EpistemicClass.OFFICIAL_DERIVED_PRODUCT],
            EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        )
        is EpistemicClass.OFFICIAL_DERIVED_PRODUCT
    )
    assert (
        propagate_epistemic_class(
            [EpistemicClass.DIRECT_OBSERVATION, EpistemicClass.MODELLED_INDICATOR],
            EpistemicClass.STATISTICAL_ESTIMATE,
        )
        is EpistemicClass.STATISTICAL_ESTIMATE
    )

    # Illegal promotions must always raise EpistemicPromotionError
    with pytest.raises(EpistemicPromotionError):
        propagate_epistemic_class(
            [EpistemicClass.DIRECT_OBSERVATION, EpistemicClass.MODELLED_INDICATOR],
            EpistemicClass.DIRECT_OBSERVATION,
        )
    with pytest.raises(EpistemicPromotionError):
        propagate_epistemic_class(
            [EpistemicClass.OFFICIAL_DERIVED_PRODUCT, EpistemicClass.SIMULATION_OR_SCENARIO],
            EpistemicClass.STATISTICAL_ESTIMATE,
        )


def test_extensive_crosswalk_weights_and_mass_conservation() -> None:
    rows = [
        CrosswalkWeightRow(
            "037006", "037006__PO_RENO", 0.70,
            "economic_enterprise_exposure_asia", CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        ),
        CrosswalkWeightRow(
            "037006", "037006__PO_SAVENA", 0.30,
            "economic_enterprise_exposure_asia", CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        ),
    ]
    validate_crosswalk_weights(
        rows,
        variable_nature=VariableNature.EXTENSIVE,
        expected_profile="economic_enterprise_exposure_asia",
        expected_basis=CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
    )
    assert_extensive_conservation(
        {"037006": 1000.0},
        {"037006__PO_RENO": 700.0, "037006__PO_SAVENA": 300.0},
    )

    # Mass leak must fail
    with pytest.raises(CrosswalkConservationError):
        assert_extensive_conservation(
            {"037006": 1000.0},
            {"037006__PO_RENO": 700.0, "037006__PO_SAVENA": 295.0},
        )

    # Non-normalized weights or wrong basis must fail
    bad_sum_rows = [
        CrosswalkWeightRow(
            "037006", "037006__PO_RENO", 0.70,
            "economic_enterprise_exposure_asia", CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        ),
        CrosswalkWeightRow(
            "037006", "037006__PO_SAVENA", 0.25,
            "economic_enterprise_exposure_asia", CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        ),
    ]
    with pytest.raises(CrosswalkConservationError):
        validate_crosswalk_weights(
            bad_sum_rows,
            variable_nature=VariableNature.EXTENSIVE,
            expected_profile="economic_enterprise_exposure_asia",
            expected_basis=CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        )

    wrong_basis_rows = [
        CrosswalkWeightRow(
            "037006", "037006__PO_RENO", 1.0,
            "economic_enterprise_exposure_asia", CrosswalkWeightBasis.AREA,
        ),
    ]
    with pytest.raises(CrosswalkConservationError):
        validate_crosswalk_weights(
            wrong_basis_rows,
            variable_nature=VariableNature.EXTENSIVE,
            expected_profile="economic_enterprise_exposure_asia",
            expected_basis=CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        )


def test_intensive_crosswalk_weights_and_bounds_preservation() -> None:
    rows = [
        CrosswalkWeightRow(
            "CELL_1", "037006", 0.40,
            "precipitation_and_meteo_drought", CrosswalkWeightBasis.AREA,
        ),
        CrosswalkWeightRow(
            "CELL_2", "037006", 0.60,
            "precipitation_and_meteo_drought", CrosswalkWeightBasis.AREA,
        ),
    ]
    validate_crosswalk_weights(
        rows,
        variable_nature=VariableNature.INTENSIVE,
        expected_profile="precipitation_and_meteo_drought",
        expected_basis=CrosswalkWeightBasis.AREA,
    )
    assert_intensive_bounds_preserved({"CELL_1": -1.8, "CELL_2": -0.6}, {"037006": -1.08})

    # Out-of-bounds intensive aggregate must fail
    with pytest.raises(CrosswalkConservationError):
        assert_intensive_bounds_preserved({"CELL_1": -1.8, "CELL_2": -0.6}, {"037006": -2.1})


def test_crosswalk_physical_support_blocks_unphysical_weights_even_when_mass_conserved() -> None:
    # Valid physical support: industrial land cover 300 m2 vs 700 m2 vs 0 m2 (forest)
    valid_rows = [
        CrosswalkWeightRow(
            "037006", "037006__SUB_A", 0.30,
            "economic_enterprise_exposure_asia",
            CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
            support_value=300.0,
        ),
        CrosswalkWeightRow(
            "037006", "037006__SUB_B", 0.70,
            "economic_enterprise_exposure_asia",
            CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
            support_value=700.0,
        ),
        CrosswalkWeightRow(
            "037006", "037006__SUB_FOREST", 0.0,
            "economic_enterprise_exposure_asia",
            CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
            support_value=0.0,
        ),
    ]
    validate_crosswalk_physical_support(
        valid_rows,
        variable_nature=VariableNature.EXTENSIVE,
        expected_profile="economic_enterprise_exposure_asia",
        expected_basis=CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
    )

    # Mass is conserved (sum == 1.0), BUT 0.20 is smeared onto zero-support forest -> MUST FAIL
    zero_support_smear = [
        CrosswalkWeightRow(
            "037006", "037006__SUB_A", 0.80,
            "economic_enterprise_exposure_asia",
            CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
            support_value=1000.0,
        ),
        CrosswalkWeightRow(
            "037006", "037006__SUB_FOREST", 0.20,
            "economic_enterprise_exposure_asia",
            CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
            support_value=0.0,
        ),
    ]
    with pytest.raises(CrosswalkConservationError):
        validate_crosswalk_physical_support(
            zero_support_smear,
            variable_nature=VariableNature.EXTENSIVE,
            expected_profile="economic_enterprise_exposure_asia",
            expected_basis=CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        )

    # Mass is conserved (sum == 1.0) and supports > 0, BUT weights do not match support proportions -> MUST FAIL
    disproportionate_rows = [
        CrosswalkWeightRow(
            "037006", "037006__SUB_A", 0.50,
            "economic_enterprise_exposure_asia",
            CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
            support_value=200.0,
        ),
        CrosswalkWeightRow(
            "037006", "037006__SUB_B", 0.50,
            "economic_enterprise_exposure_asia",
            CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
            support_value=800.0,
        ),
    ]
    with pytest.raises(CrosswalkConservationError):
        validate_crosswalk_physical_support(
            disproportionate_rows,
            variable_nature=VariableNature.EXTENSIVE,
            expected_profile="economic_enterprise_exposure_asia",
            expected_basis=CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        )


def test_aggregation_gate_blocks_unvalidated_drivers() -> None:
    statuses = {
        "fluvial_flood": ValidationStatus.EMPIRICALLY_VALIDATED,
        "pluvial_flood": ValidationStatus.UNVALIDATED,
    }
    with pytest.raises(UnvalidatedDriverError):
        assert_drivers_validated_for_aggregation(statuses, ["fluvial_flood", "pluvial_flood"])

    pilot_statuses = {
        "fluvial_flood": ValidationStatus.PILOT_VALIDATED,
        "economic_exposure": ValidationStatus.PILOT_VALIDATED,
    }
    with pytest.raises(UnvalidatedDriverError):
        assert_drivers_validated_for_aggregation(pilot_statuses, ["fluvial_flood", "economic_exposure"])
    assert_drivers_validated_for_aggregation(
        pilot_statuses, ["fluvial_flood", "economic_exposure"], allow_pilot=True
    )


def test_geographic_hierarchy_relations_enforce_tree_and_region_many_to_many() -> None:
    # Valid: Emilia-Romagna (08) spans ITB, ITC, ITE; Sele (ITF_SELE_MAIN) spans Campania (15) & Basilicata (17)
    valid_rels = [
        GeographicHierarchyRelation("08", "ITB", "ITB_PO", "ITB_PO_SECCHIA"),
        GeographicHierarchyRelation("08", "ITC", "ITC_MAGRA", "ITC_MAGRA_UPPER"),
        GeographicHierarchyRelation("08", "ITE", "ITE_MARECCHIA", "ITE_MARECCHIA_UPPER"),
        GeographicHierarchyRelation("15", "ITF", "ITF_SELE", "ITF_SELE_MAIN"),
        GeographicHierarchyRelation("17", "ITF", "ITF_SELE", "ITF_SELE_MAIN"),
    ]
    validate_geographic_hierarchy_relations(valid_rels)

    # Deprecated historical ITD must be rejected
    with pytest.raises(GovernanceViolationError):
        validate_geographic_hierarchy_relations(
            [GeographicHierarchyRelation("09", "ITD", "ITD_SERCHIO", "ITD_SERCHIO_MAIN")]
        )

    # Same subbasin assigned to two different basins must fail
    with pytest.raises(GovernanceViolationError):
        validate_geographic_hierarchy_relations(
            [
                GeographicHierarchyRelation("08", "ITB", "ITB_PO", "SUB_DUP"),
                GeographicHierarchyRelation("08", "ITB", "ITB_RENO", "SUB_DUP"),
            ]
        )

    # Same basin assigned to two different districts must fail
    with pytest.raises(GovernanceViolationError):
        validate_geographic_hierarchy_relations(
            [
                GeographicHierarchyRelation("08", "ITB", "BASIN_DUP", "SUB_1"),
                GeographicHierarchyRelation("08", "ITC", "BASIN_DUP", "SUB_2"),
            ]
        )


def test_mutually_exclusive_hazard_shares_require_post_classification_stage() -> None:
    unclassified = validate_mutually_exclusive_hazard_shares(0.15, 0.25, 0.30)
    assert math.isclose(unclassified, 0.30, abs_tol=1e-9)
    assert math.isclose(validate_mutually_exclusive_hazard_shares(0.0, 0.0, 0.0), 1.0, abs_tol=1e-9)

    # Cannot apply P3+P2+P1 <= 1 blindly to raw source geometries
    with pytest.raises(GovernanceViolationError):
        validate_mutually_exclusive_hazard_shares(
            0.15, 0.25, 0.30, stage=HazardClassificationStage.RAW_SOURCE_GEOMETRIES
        )

    # Overlapping classified shares summing above 1.0 must fail
    with pytest.raises(CrosswalkConservationError):
        validate_mutually_exclusive_hazard_shares(0.45, 0.40, 0.30)

    # Negative share must fail
    with pytest.raises(CrosswalkConservationError):
        validate_mutually_exclusive_hazard_shares(-0.05, 0.20, 0.10)


def test_maup_sensitivity_distinguishes_scale_zoning_and_weighting_effects() -> None:
    primary = {"ITB_PO_SECCHIA": 850.0, "ITF_SELE_MAIN": 150.0}
    naive_area = {"ITB_PO_SECCHIA": 500.0, "ITF_SELE_MAIN": 500.0}

    weight_report = evaluate_maup_sensitivity(
        primary,
        naive_area,
        dimension=MaupDimension.WEIGHTING_VARIABLE_EFFECT,
        primary_spec="industrial_commercial_land_cover",
        alternative_spec="area",
        max_relative_divergence=0.10,
    )
    assert weight_report.dimension is MaupDimension.WEIGHTING_VARIABLE_EFFECT
    assert weight_report.exceeds_threshold is True
    assert set(weight_report.flagged_units) == {"ITB_PO_SECCHIA", "ITF_SELE_MAIN"}

    scale_report = evaluate_maup_sensitivity(
        {"ITB_PO_SECCHIA": 850.0, "ITF_SELE_MAIN": 150.0},
        {"ITB_PO_SECCHIA": 820.0, "ITF_SELE_MAIN": 155.0},
        dimension=MaupDimension.SCALE_EFFECT,
        primary_spec="LAU_x_subbasin",
        alternative_spec="NUTS3_aggregate",
        max_relative_divergence=0.10,
    )
    assert scale_report.dimension is MaupDimension.SCALE_EFFECT
    assert scale_report.exceeds_threshold is False

    zoning_report = evaluate_maup_sensitivity(
        {"ITB_PO_SECCHIA": 850.0, "ITF_SELE_MAIN": 150.0},
        {"ITB_PO_SECCHIA": 700.0, "ITF_SELE_MAIN": 150.0},
        dimension=MaupDimension.ZONING_EFFECT,
        primary_spec="OMI_zones",
        alternative_spec="administrative_LAU",
        max_relative_divergence=0.10,
    )
    assert zoning_report.dimension is MaupDimension.ZONING_EFFECT
    assert zoning_report.flagged_units == ("ITB_PO_SECCHIA",)


def test_hydrometeo_admissibility_separates_precipitation_and_discharge_beyond_20y() -> None:
    precip_crit = HydrometeoAdmissibilityCriteria.from_yaml_config(
        MODEL_CONFIG_PATH, HydrometeoVariableType.PRECIPITATION
    )
    disch_crit = HydrometeoAdmissibilityCriteria.from_yaml_config(
        MODEL_CONFIG_PATH, HydrometeoVariableType.DISCHARGE
    )

    # 25 years nominal duration is NOT sufficient if missing_pct/gaps/metadata fail
    poor_precip = HydrometeoNetworkAssessment(
        subbasin_id="ITF_SELE_MAIN",
        variable_type=HydrometeoVariableType.PRECIPITATION,
        duration_years=25.0,
        missing_pct=18.5,
        max_contiguous_gap_days=180,
        n_stations=2,
        spatial_distribution_ok=False,
        hydrological_representativeness_ok=True,
        metadata_changes_documented=False,
    )
    ok, reasons = poor_precip.evaluate_admissibility(precip_crit)
    assert ok is False
    assert len(reasons) == 5

    # Valid discharge network passes separately from precipitation
    good_disch = HydrometeoNetworkAssessment(
        subbasin_id="ITB_PO_SECCHIA",
        variable_type=HydrometeoVariableType.DISCHARGE,
        duration_years=28.0,
        missing_pct=4.2,
        max_contiguous_gap_days=30,
        n_stations=3,
        spatial_distribution_ok=True,
        hydrological_representativeness_ok=True,
        metadata_changes_documented=True,
    )
    ok_d, reasons_d = good_disch.evaluate_admissibility(disch_crit)
    assert ok_d is True
    assert reasons_d == []


def test_cumulative_flood_hierarchy_decomposition_and_separate_landslide_validation() -> None:
    # Real Carpi (036005) IdroGEO values: cumulative P3 <= P2 <= P1 with slight boundary vintage excess
    cum = validate_cumulative_flood_hazard_hierarchy(
        p3_area=12.76, p2_area=131.573, p1_area=131.573, total_area=131.538
    )
    assert math.isclose(cum.boundary_vintage_excess, 0.035, abs_tol=1e-6)

    # Non-monotonic raw flood areas (P3 > P2) must fail
    with pytest.raises(CrosswalkConservationError):
        validate_cumulative_flood_hazard_hierarchy(
            p3_area=20.0, p2_area=10.0, p1_area=30.0, total_area=100.0
        )

    # Explicit transformation decomposes cumulative areas into disjoint mutually exclusive shares
    decomposed = decompose_cumulative_flood_to_mutually_exclusive_shares(
        p3_area=12.76, p2_area=131.573, p1_area=131.573, total_area=131.538
    )
    assert math.isclose(
        decomposed.p3_share
        + decomposed.p2_only_share
        + decomposed.p1_only_share
        + decomposed.unclassified_share,
        1.0,
        abs_tol=1e-9,
    )
    assert math.isclose(decomposed.p1_only_share, 0.0, abs_tol=1e-9)

    # Landslides (Siena 052032) are natively mutually exclusive and validated separately
    unclass_fr = validate_mutually_exclusive_landslide_areas(
        p4_area=1.397, p3_area=7.344, p2_area=20.887, p1_area=69.355, aa_area=0.0, total_area=118.506
    )
    assert 0.15 < unclass_fr < 0.18

    # Overlapping landslide sum > total_area must fail
    with pytest.raises(CrosswalkConservationError):
        validate_mutually_exclusive_landslide_areas(
            p4_area=40.0, p3_area=40.0, p2_area=40.0, p1_area=0.0, aa_area=0.0, total_area=100.0
        )
