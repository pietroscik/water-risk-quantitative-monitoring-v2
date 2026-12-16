"""Executable LAU x Subbasin crosswalk & MAUP sensitivity engine (Linea C — controlled test scope).

Implements deterministic, zero-fallback crosswalk weight construction and application on top of
the Phase 0 contracts in water_risk.contracts:
  - build_crosswalk_weights_from_support(): builds validated CrosswalkWeightRow tables from
    explicit geometric/physical support cells (no centroid join, no nearest-basin fallback);
  - apply_extensive_crosswalk(): redistributes extensive totals (e.g. population, local units,
    employees, exposure value) and enforces assert_extensive_conservation();
  - apply_intensive_crosswalk(): aggregates intensive rates/indices (e.g. hazard share, mean
    depth/rainfall) and enforces assert_intensive_bounds_preserved();
  - run_weighting_maup_comparison(): quantifies MAUP sensitivity across two weighting variables
    (e.g. AREA_SHARE vs BUILT_UP_SHARE / POPULATION_SHARE) via evaluate_maup_sensitivity().

Governance lock:
  - Empirical crosswalk execution remains blocked until Phase 1 Gate 1.2/1.3 closure.
  - Calling the engine with is_controlled_test_fixture=False raises GovernanceViolationError
    fail-closed.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from water_risk.contracts import (
    CrosswalkConservationError,
    CrosswalkWeightBasis,
    CrosswalkWeightRow,
    GovernanceViolationError,
    MaupDimension,
    MaupSensitivityReport,
    MissingDataError,
    VariableNature,
    assert_extensive_conservation,
    assert_intensive_bounds_preserved,
    evaluate_maup_sensitivity,
    validate_crosswalk_physical_support,
)


@dataclass(frozen=True)
class IntersectionSupportCell:
    """Single source x target geometric intersection carrying explicit physical/economic support."""

    source_unit_id: str
    target_unit_id: str
    intersection_area_km2: float
    support_value: float

    def __post_init__(self) -> None:
        if not self.source_unit_id.strip() or not self.target_unit_id.strip():
            raise CrosswalkConservationError("source_unit_id and target_unit_id must be non-empty.")
        if not math.isfinite(self.intersection_area_km2) or self.intersection_area_km2 < 0.0:
            raise CrosswalkConservationError(
                f"Invalid intersection_area_km2={self.intersection_area_km2} "
                f"for ({self.source_unit_id} -> {self.target_unit_id})."
            )
        if not math.isfinite(self.support_value) or self.support_value < 0.0:
            raise CrosswalkConservationError(
                f"Invalid support_value={self.support_value} "
                f"for ({self.source_unit_id} -> {self.target_unit_id})."
            )


def _enforce_linea_c_controlled_scope(is_controlled_test_fixture: bool) -> None:
    if not is_controlled_test_fixture:
        raise GovernanceViolationError(
            "Empirical LAU x Subbasin crosswalk execution is blocked until Phase 1 Gate 1.2/1.3 "
            "metrological validation closes (dataset_verified == 0/22). "
            "Only controlled Linea C test fixtures (is_controlled_test_fixture=True) are permitted."
        )


def build_crosswalk_weights_from_support(
    cells: Sequence[IntersectionSupportCell],
    *,
    variable_nature: VariableNature,
    variable_profile: str,
    weight_basis: CrosswalkWeightBasis,
    min_intersection_area_km2: float = 0.01,
    tolerance: float = 1e-6,
    is_controlled_test_fixture: bool = False,
) -> tuple[CrosswalkWeightRow, ...]:
    """Build and physically validate CrosswalkWeightRow entries from intersection support cells.

    Sliver intersections below min_intersection_area_km2 are excluded explicitly (never silently
    reassigned to a nearest basin). Units whose total physical support is zero raise
    MissingDataError rather than falling back to area share or zero weights.
    """
    _enforce_linea_c_controlled_scope(is_controlled_test_fixture)
    if not cells:
        raise CrosswalkConservationError("Cannot build crosswalk from empty intersection cells.")
    if not math.isfinite(min_intersection_area_km2) or min_intersection_area_km2 < 0.0:
        raise CrosswalkConservationError(f"Invalid min_intersection_area_km2: {min_intersection_area_km2}")

    seen_pairs: set[tuple[str, str]] = set()
    kept_cells: list[IntersectionSupportCell] = []
    for c in cells:
        pair = (c.source_unit_id, c.target_unit_id)
        if pair in seen_pairs:
            raise CrosswalkConservationError(f"Duplicate intersection cell detected: {pair}")
        seen_pairs.add(pair)
        if c.intersection_area_km2 >= min_intersection_area_km2:
            kept_cells.append(c)

    if not kept_cells:
        raise MissingDataError(
            f"All intersection cells were below sliver threshold {min_intersection_area_km2} km2."
        )

    grouped: dict[str, list[IntersectionSupportCell]] = defaultdict(list)
    for c in kept_cells:
        key = c.source_unit_id if variable_nature is VariableNature.EXTENSIVE else c.target_unit_id
        grouped[key].append(c)

    rows: list[CrosswalkWeightRow] = []
    for unit_id in sorted(grouped):
        members = sorted(grouped[unit_id], key=lambda x: (x.source_unit_id, x.target_unit_id))
        total_support = sum(m.support_value for m in members)
        if total_support <= 0.0:
            raise MissingDataError(
                f"Zero total physical support for {variable_nature.value} unit '{unit_id}': "
                "no silent area/centroid fallback is permitted."
            )
        for m in members:
            w = 0.0 if m.support_value == 0.0 else (m.support_value / total_support)
            rows.append(
                CrosswalkWeightRow(
                    source_unit_id=m.source_unit_id,
                    target_unit_id=m.target_unit_id,
                    weight=w,
                    variable_profile=variable_profile,
                    weight_basis=weight_basis,
                    support_value=m.support_value,
                )
            )

    validate_crosswalk_physical_support(
        rows,
        variable_nature=variable_nature,
        expected_profile=variable_profile,
        expected_basis=weight_basis,
        tolerance=tolerance,
    )
    return tuple(rows)


def apply_extensive_crosswalk(
    source_values: Mapping[str, float],
    weights: Sequence[CrosswalkWeightRow],
    *,
    expected_profile: str,
    expected_basis: CrosswalkWeightBasis,
    rtol: float = 1e-6,
    atol: float = 1e-9,
    is_controlled_test_fixture: bool = False,
) -> dict[str, float]:
    """Redistribute extensive quantities from source to target units with strict mass conservation."""
    _enforce_linea_c_controlled_scope(is_controlled_test_fixture)
    validate_crosswalk_physical_support(
        weights,
        variable_nature=VariableNature.EXTENSIVE,
        expected_profile=expected_profile,
        expected_basis=expected_basis,
    )

    covered_sources = {r.source_unit_id for r in weights}
    missing_sources = set(source_values.keys()) - covered_sources
    if missing_sources:
        raise MissingDataError(
            f"Source units missing from extensive crosswalk (no nearest-basin fallback): {sorted(missing_sources)}"
        )

    for src_id, val in source_values.items():
        if val is None or isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise MissingDataError(f"Missing or non-finite extensive value for source '{src_id}': {val!r}")

    target_totals: dict[str, float] = defaultdict(float)
    for row in weights:
        if row.source_unit_id not in source_values:
            raise MissingDataError(
                f"Crosswalk references source '{row.source_unit_id}' absent from source_values."
            )
        target_totals[row.target_unit_id] += float(source_values[row.source_unit_id]) * row.weight

    result = dict(sorted(target_totals.items()))
    assert_extensive_conservation(source_values, result, rtol=rtol, atol=atol)
    return result


def apply_intensive_crosswalk(
    source_values: Mapping[str, float],
    weights: Sequence[CrosswalkWeightRow],
    *,
    expected_profile: str,
    expected_basis: CrosswalkWeightBasis,
    atol: float = 1e-9,
    is_controlled_test_fixture: bool = False,
) -> dict[str, float]:
    """Aggregate intensive quantities onto target units preserving convex [min, max] bounds."""
    _enforce_linea_c_controlled_scope(is_controlled_test_fixture)
    validate_crosswalk_physical_support(
        weights,
        variable_nature=VariableNature.INTENSIVE,
        expected_profile=expected_profile,
        expected_basis=expected_basis,
    )

    for row in weights:
        if row.source_unit_id not in source_values:
            raise MissingDataError(
                f"Crosswalk references source '{row.source_unit_id}' absent from intensive source_values."
            )
        val = source_values[row.source_unit_id]
        if val is None or isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise MissingDataError(
                f"Missing or non-finite intensive value for source '{row.source_unit_id}': {val!r}"
            )

    target_vals: dict[str, float] = defaultdict(float)
    for row in weights:
        target_vals[row.target_unit_id] += float(source_values[row.source_unit_id]) * row.weight

    result = dict(sorted(target_vals.items()))
    assert_intensive_bounds_preserved(source_values, result, atol=atol)
    return result


def run_weighting_maup_comparison(
    source_values: Mapping[str, float],
    *,
    primary_cells: Sequence[IntersectionSupportCell],
    primary_basis: CrosswalkWeightBasis,
    alternative_cells: Sequence[IntersectionSupportCell],
    alternative_basis: CrosswalkWeightBasis,
    variable_nature: VariableNature,
    variable_profile: str,
    max_relative_divergence: float = 0.10,
    is_controlled_test_fixture: bool = False,
) -> dict[str, Any]:
    """Compare two crosswalk weighting specifications and return a formal MAUP sensitivity report."""
    _enforce_linea_c_controlled_scope(is_controlled_test_fixture)
    w_primary = build_crosswalk_weights_from_support(
        primary_cells,
        variable_nature=variable_nature,
        variable_profile=variable_profile,
        weight_basis=primary_basis,
        is_controlled_test_fixture=True,
    )
    w_alt = build_crosswalk_weights_from_support(
        alternative_cells,
        variable_nature=variable_nature,
        variable_profile=variable_profile,
        weight_basis=alternative_basis,
        is_controlled_test_fixture=True,
    )

    if variable_nature is VariableNature.EXTENSIVE:
        primary_out = apply_extensive_crosswalk(
            source_values,
            w_primary,
            expected_profile=variable_profile,
            expected_basis=primary_basis,
            is_controlled_test_fixture=True,
        )
        alt_out = apply_extensive_crosswalk(
            source_values,
            w_alt,
            expected_profile=variable_profile,
            expected_basis=alternative_basis,
            is_controlled_test_fixture=True,
        )
    else:
        primary_out = apply_intensive_crosswalk(
            source_values,
            w_primary,
            expected_profile=variable_profile,
            expected_basis=primary_basis,
            is_controlled_test_fixture=True,
        )
        alt_out = apply_intensive_crosswalk(
            source_values,
            w_alt,
            expected_profile=variable_profile,
            expected_basis=alternative_basis,
            is_controlled_test_fixture=True,
        )

    report: MaupSensitivityReport = evaluate_maup_sensitivity(
        primary_out,
        alt_out,
        dimension=MaupDimension.WEIGHTING_VARIABLE_EFFECT,
        primary_spec=f"{variable_profile}:{primary_basis.value}",
        alternative_spec=f"{variable_profile}:{alternative_basis.value}",
        max_relative_divergence=max_relative_divergence,
    )
    return {
        "controlled_test_only": True,
        "scientific_validation_implied": False,
        "primary_values": primary_out,
        "alternative_values": alt_out,
        "maup_report": report,
    }
