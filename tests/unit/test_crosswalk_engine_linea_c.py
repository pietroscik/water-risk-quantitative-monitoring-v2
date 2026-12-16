"""Unit tests for the Linea C LAU x Subbasin crosswalk & MAUP sensitivity engine."""

from __future__ import annotations

import pytest

from water_risk.contracts import (
    CrosswalkConservationError,
    CrosswalkWeightBasis,
    GovernanceViolationError,
    MaupDimension,
    MissingDataError,
    VariableNature,
)
from water_risk.geography.crosswalk_engine import (
    IntersectionSupportCell,
    apply_extensive_crosswalk,
    apply_intensive_crosswalk,
    build_crosswalk_weights_from_support,
    run_weighting_maup_comparison,
)


def test_crosswalk_engine_blocks_empirical_execution_during_phase1() -> None:
    """Empirical crosswalk execution must fail-closed while Gate 1.2/1.3 is open."""
    cells = [
        IntersectionSupportCell("LAU_A", "SUB_1", 10.0, 100.0),
        IntersectionSupportCell("LAU_A", "SUB_2", 5.0, 50.0),
    ]
    with pytest.raises(GovernanceViolationError, match="blocked until Phase 1"):
        build_crosswalk_weights_from_support(
            cells,
            variable_nature=VariableNature.EXTENSIVE,
            variable_profile="population_exposure",
            weight_basis=CrosswalkWeightBasis.POPULATION_CENSUS_CELLS,
            is_controlled_test_fixture=False,
        )


def test_extensive_crosswalk_conserves_mass_respects_zero_support_and_drops_slivers() -> None:
    """Extensive crosswalk preserves exact totals, enforces weight==0 where support==0, and drops slivers."""
    cells = [
        # LAU_1 split across SUB_1 (pop 800), SUB_2 (pop 200), SUB_3 (pop 0 -> weight MUST be 0)
        IntersectionSupportCell("LAU_1", "SUB_1", 12.0, 800.0),
        IntersectionSupportCell("LAU_1", "SUB_2", 8.0, 200.0),
        IntersectionSupportCell("LAU_1", "SUB_3", 4.0, 0.0),
        # Sliver < 0.01 km2 -> excluded explicitly
        IntersectionSupportCell("LAU_1", "SUB_SLIVER", 0.004, 5.0),
        # LAU_2 entirely in SUB_2
        IntersectionSupportCell("LAU_2", "SUB_2", 15.0, 500.0),
    ]
    weights = build_crosswalk_weights_from_support(
        cells,
        variable_nature=VariableNature.EXTENSIVE,
        variable_profile="population_exposure",
        weight_basis=CrosswalkWeightBasis.POPULATION_CENSUS_CELLS,
        min_intersection_area_km2=0.01,
        is_controlled_test_fixture=True,
    )
    assert all(r.target_unit_id != "SUB_SLIVER" for r in weights)
    sub3_row = next(r for r in weights if r.target_unit_id == "SUB_3")
    assert sub3_row.weight == 0.0

    src = {"LAU_1": 1000.0, "LAU_2": 500.0}
    out = apply_extensive_crosswalk(
        src,
        weights,
        expected_profile="population_exposure",
        expected_basis=CrosswalkWeightBasis.POPULATION_CENSUS_CELLS,
        is_controlled_test_fixture=True,
    )
    assert out["SUB_1"] == pytest.approx(800.0, abs=1e-9)
    assert out["SUB_2"] == pytest.approx(700.0, abs=1e-9)
    assert out["SUB_3"] == pytest.approx(0.0, abs=1e-9)
    assert sum(out.values()) == pytest.approx(1500.0, abs=1e-9)

    # Missing source unit -> MissingDataError (no nearest-basin fallback)
    with pytest.raises(MissingDataError, match="missing from extensive crosswalk"):
        apply_extensive_crosswalk(
            {**src, "LAU_UNMAPPED": 10.0},
            weights,
            expected_profile="population_exposure",
            expected_basis=CrosswalkWeightBasis.POPULATION_CENSUS_CELLS,
            is_controlled_test_fixture=True,
        )


def test_intensive_crosswalk_preserves_bounds_and_rejects_zero_total_support() -> None:
    """Intensive crosswalk stays inside [min, max] and refuses zero-support fallback."""
    cells = [
        IntersectionSupportCell("LAU_1", "SUB_A", 30.0, 30.0),
        IntersectionSupportCell("LAU_2", "SUB_A", 70.0, 70.0),
    ]
    weights = build_crosswalk_weights_from_support(
        cells,
        variable_nature=VariableNature.INTENSIVE,
        variable_profile="rainfall_intensity",
        weight_basis=CrosswalkWeightBasis.AREA,
        is_controlled_test_fixture=True,
    )
    out = apply_intensive_crosswalk(
        {"LAU_1": 100.0, "LAU_2": 200.0},
        weights,
        expected_profile="rainfall_intensity",
        expected_basis=CrosswalkWeightBasis.AREA,
        is_controlled_test_fixture=True,
    )
    assert out["SUB_A"] == pytest.approx(170.0, abs=1e-9)

    # Zero total support -> MissingDataError (no silent area fallback)
    zero_cells = [
        IntersectionSupportCell("LAU_1", "SUB_EMPTY", 10.0, 0.0),
        IntersectionSupportCell("LAU_2", "SUB_EMPTY", 15.0, 0.0),
    ]
    with pytest.raises(MissingDataError, match="Zero total physical support"):
        build_crosswalk_weights_from_support(
            zero_cells,
            variable_nature=VariableNature.INTENSIVE,
            variable_profile="economic_rate",
            weight_basis=CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
            is_controlled_test_fixture=True,
        )

    # Duplicate cell -> CrosswalkConservationError
    with pytest.raises(CrosswalkConservationError, match="Duplicate intersection cell"):
        build_crosswalk_weights_from_support(
            [cells[0], cells[0]],
            variable_nature=VariableNature.INTENSIVE,
            variable_profile="rainfall_intensity",
            weight_basis=CrosswalkWeightBasis.AREA,
            is_controlled_test_fixture=True,
        )


def test_weighting_maup_comparison_flags_divergence_between_area_and_built_up_shares() -> None:
    """Verify MAUP sensitivity flags units where area-weighting diverges sharply from built-up weighting."""
    # LAU_1 has 90% of its area in mountain SUB_1, but 90% of its built-up/industrial footprint in valley SUB_2!
    area_cells = [
        IntersectionSupportCell("LAU_1", "SUB_1", 90.0, 90.0),
        IntersectionSupportCell("LAU_1", "SUB_2", 10.0, 10.0),
    ]
    builtup_cells = [
        IntersectionSupportCell("LAU_1", "SUB_1", 90.0, 10.0),
        IntersectionSupportCell("LAU_1", "SUB_2", 10.0, 90.0),
    ]
    res = run_weighting_maup_comparison(
        {"LAU_1": 1000.0},
        primary_cells=builtup_cells,
        primary_basis=CrosswalkWeightBasis.INDUSTRIAL_COMMERCIAL_LAND_COVER,
        alternative_cells=area_cells,
        alternative_basis=CrosswalkWeightBasis.AREA,
        variable_nature=VariableNature.EXTENSIVE,
        variable_profile="industrial_exposure",
        max_relative_divergence=0.10,
        is_controlled_test_fixture=True,
    )
    assert res["controlled_test_only"] is True
    assert res["scientific_validation_implied"] is False
    report = res["maup_report"]
    assert report.dimension is MaupDimension.WEIGHTING_VARIABLE_EFFECT
    assert report.exceeds_threshold is True
    assert set(report.flagged_units) == {"SUB_1", "SUB_2"}
    assert report.max_abs_rel_diff == pytest.approx(800.0 / 900.0, abs=1e-6)
