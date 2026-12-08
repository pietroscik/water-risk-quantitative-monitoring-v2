"""Pure-Python deterministic truth-table classifier for planar-noded flood hazard faces.

Implements the conceptual exclusive-band decomposition and anomaly-resolution rule
without heuristics or input-order dependence:
    A3 = P3
    A2 = P2 \\ P3
    A1 = P1 \\ (P2 U P3)
    UNMAPPED_NON_SCENARIO_FACE_000 = outside snapped (P1 U P2 U P3)

Explicitly separates four governance levels:
    1. SOURCE_NESTING: nesting property of the original ISPRA scenarios (P3 <= P2 <= P1).
    2. SNAPPED_MEMBERSHIP: membership in 1 mm normalized geometries (includes non-nested
       post-snap boundary slivers such as (1,1,0), (1,0,1), (1,0,0), (0,1,0)).
    3. EXCLUSIVE_CLASSIFICATION: deterministic precedence rule assigning faces to A3/A2/A1
       (resolves post-snap anomalies; does NOT restore original source nesting).
    4. TOPOLOGICAL_VALIDITY: zero invalid geometries and zero inter-band overlap on the
       derived product (does NOT constitute proof of SOURCE_NESTING).

Separated from geospatial library dependencies so all truth-table invariants are
verified in lightweight CI environments (Python 3.11-3.13) as well as full geo runs.
"""

from __future__ import annotations

from collections.abc import Mapping

FOUR_LEVEL_NORMALIZATION_FRAMEWORK: Mapping[str, str] = {
    "SOURCE_NESTING": "Nesting of original ISPRA source geometries (P3 subset of P2, P2 subset of P1).",
    "SNAPPED_MEMBERSHIP": "Boolean membership in 1 mm normalized geometries (s3, s2, s1), explicitly retaining non-nested post-snap boundary slivers.",
    "EXCLUSIVE_CLASSIFICATION": "Deterministic anomaly-resolution precedence rule (A3=P3; A2=P2\\P3; A1=P1\\(P2 U P3)); does NOT restore original source nesting.",
    "TOPOLOGICAL_VALIDITY": "Absence of invalid geometries and inter-band overlaps in the derived exclusive product; NOT proof of SOURCE_NESTING.",
}

UNMAPPED_FACE_CLASS = "UNMAPPED_NON_SCENARIO_FACE_000"

TRUTH_TABLE_LABELS: Mapping[tuple[int, int, int], tuple[str, str]] = {
    (1, 1, 1): ("A3_P3", "consistent_nesting_P3_in_P2_in_P1"),
    (1, 1, 0): ("A3_P3", "post_1mm_snap_non_nested_sliver_P3_P2_outside_P1_resolved_to_A3"),
    (1, 0, 1): ("A3_P3", "post_1mm_snap_non_nested_sliver_P3_outside_P2_inside_P1_resolved_to_A3"),
    (1, 0, 0): ("A3_P3", "post_1mm_snap_non_nested_sliver_P3_outside_P2_and_P1_resolved_to_A3"),
    (0, 1, 1): ("A2_P2_minus_P3", "consistent_nesting_P2_minus_P3_inside_P1"),
    (0, 1, 0): ("A2_P2_minus_P3", "post_1mm_snap_non_nested_sliver_P2_outside_P1_resolved_to_A2"),
    (0, 0, 1): ("A1_P1_minus_P2_U_P3", "consistent_exclusive_P1_minus_P2_U_P3"),
    (0, 0, 0): (
        UNMAPPED_FACE_CLASS,
        "topologically_outside_snapped_P3_P2_P1_unmapped_in_scenarios_no_hydrological_claim",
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
