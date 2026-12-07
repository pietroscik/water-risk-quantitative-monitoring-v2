"""Pure-Python deterministic truth-table classifier for planar-noded flood hazard faces.

Implements the conceptual exclusive-band decomposition rule without heuristics or
input-order dependence:
    A3 = P3
    A2 = P2 \\ P3
    A1 = P1 \\ (P2 U P3)
    EXCLUDED_EXTERIOR_HOLE = outside (P1 U P2 U P3)

Separated from geospatial library dependencies so the truth-table invariants are
always verified in lightweight CI environments (Python 3.11-3.13) as well as in
full geospatial runs.
"""

from __future__ import annotations

from collections.abc import Mapping

TRUTH_TABLE_LABELS: Mapping[tuple[int, int, int], tuple[str, str]] = {
    (1, 1, 1): ("A3_P3", "consistent_nesting_P3_in_P2_in_P1"),
    (1, 1, 0): ("A3_P3", "post_1mm_snap_boundary_sliver_P3_P2_outside_P1"),
    (1, 0, 1): ("A3_P3", "post_1mm_snap_boundary_sliver_P3_outside_P2_inside_P1"),
    (1, 0, 0): ("A3_P3", "post_1mm_snap_boundary_sliver_P3_outside_P2_and_P1"),
    (0, 1, 1): ("A2_P2_minus_P3", "consistent_nesting_P2_minus_P3_inside_P1"),
    (0, 1, 0): ("A2_P2_minus_P3", "post_1mm_snap_boundary_sliver_P2_outside_P1"),
    (0, 0, 1): ("A1_P1_minus_P2_U_P3", "consistent_exclusive_P1_minus_P2_U_P3"),
    (0, 0, 0): (
        "EXCLUDED_EXTERIOR_HOLE",
        "interior_dry_island_hole_outside_all_three_scenarios",
    ),
}

ASSIGNABLE_EXCLUSIVE_BANDS: frozenset[str] = frozenset(
    {"A3_P3", "A2_P2_minus_P3", "A1_P1_minus_P2_U_P3"}
)


def classify_face_membership(in_p3: bool, in_p2: bool, in_p1: bool) -> tuple[str, str]:
    """Classify one planar face from its boolean membership in (P3, P2, P1).

    Returns (assigned_class, classification_reason). Guaranteed exhaustive across
    all 8 boolean combinations and strictly independent of input feature order.
    """
    key = (int(bool(in_p3)), int(bool(in_p2)), int(bool(in_p1)))
    return TRUTH_TABLE_LABELS[key]
