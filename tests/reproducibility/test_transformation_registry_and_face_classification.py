"""Reproducibility, face-classification, full-precision balance, and historical-lineage tests.

Pure-Python tests execute in all CI environments (Python 3.11-3.13 without geospatial extras);
geospatial Shapely partition tests run whenever `shapely` is available in the environment.
"""

from __future__ import annotations

import hashlib
import importlib.util
import itertools
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from water_risk.validation.face_classification import (
    ASSIGNABLE_EXCLUSIVE_BANDS,
    FOUR_LEVEL_NORMALIZATION_FRAMEWORK,
    TRUTH_TABLE_LABELS,
    UNMAPPED_FACE_CLASS,
    classify_face_membership,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = REPO_ROOT / "config" / "transformation_registry.yaml"
SOURCES_PATH = REPO_ROOT / "config" / "sources.yaml"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"
OMBRONE_MANIFEST = (
    PROCESSED_DIR / "phase1_gate13_derived" / "ispra_flood_ombrone_exclusive_v1.gpkg.manifest.json"
)
OMBRONE_SCRIPT = REPO_ROOT / "scripts" / "phase1_derive_ispra_flood_ombrone_exclusive.py"
GATE12_SCRIPT = REPO_ROOT / "scripts" / "phase1_audit_gate12_hydrometeo.py"
LOCAL_AUDIT_131_JSON = REPO_ROOT / "outputs" / "phase1_audit_integrative_131_ombrone.json"
LOCAL_FACES_000_CATALOG = (
    REPO_ROOT / "outputs" / "phase1_audit_integrative_131_faces_000_catalog.json"
)


def _canonical_lf_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def _canonical_lf_sha256(path: Path) -> str:
    return _canonical_lf_sha256_bytes(path.read_bytes())


def _git_commit_present(commit_sha: str) -> bool:
    try:
        res = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "cat-file", "-e", f"{commit_sha}^{{commit}}"],
            check=False,
            capture_output=True,
        )
        return res.returncode == 0
    except OSError:
        return False


def _git_show_canonical_lf_sha256(commit_sha: str, rel_path: str) -> str:
    raw = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "show", f"{commit_sha}:{rel_path}"]
    )
    return _canonical_lf_sha256_bytes(raw)


def test_face_classification_truth_table_is_exhaustive_and_deterministic() -> None:
    """All 8 boolean combinations of (in_p3, in_p2, in_p1) map deterministically with zero orphans."""
    assert len(TRUTH_TABLE_LABELS) == 8
    assert set(FOUR_LEVEL_NORMALIZATION_FRAMEWORK) == {
        "SOURCE_NESTING",
        "SNAPPED_MEMBERSHIP",
        "EXCLUSIVE_CLASSIFICATION",
        "TOPOLOGICAL_VALIDITY",
    }
    seen: dict[tuple[bool, bool, bool], tuple[str, str]] = {}
    for in_p3, in_p2, in_p1 in itertools.product((False, True), repeat=3):
        assigned, reason = classify_face_membership(in_p3, in_p2, in_p1)
        assert reason
        seen[(in_p3, in_p2, in_p1)] = (assigned, reason)
        if in_p3:
            assert assigned == "A3_P3"
        elif in_p2:
            assert assigned == "A2_P2_minus_P3"
        elif in_p1:
            assert assigned == "A1_P1_minus_P2_U_P3"
        else:
            assert assigned == UNMAPPED_FACE_CLASS
            assert assigned not in ASSIGNABLE_EXCLUSIVE_BANDS
            assert "dry" not in reason.lower()

    for key in reversed(list(seen)):
        assert classify_face_membership(*key) == seen[key]


def test_full_precision_balance_reconstructs_a3_a2_a1_and_union_within_tolerance() -> None:
    """Recompute A3, A2, A1, SUM, A1 set identity, and union-vs-sum directly from full-precision JSON."""
    payload = json.loads(OMBRONE_MANIFEST.read_text(encoding="utf-8"))
    reconc = payload["zero_residual_delta_reconciliation"]
    per_cls = reconc["per_class_full_precision_m2"]
    tol = payload["acceptance_criteria"]["tolerances"]["arithmetic_reconciliation_max_residual_m2"]
    assert tol <= 1e-6

    class_deltas: dict[str, float] = {}
    for cls_name in ("A3_P3", "A2_P2_minus_P3", "A1_P1_minus_P2_U_P3", "SUM_A3_A2_A1"):
        row = per_cls[cls_name]
        direct_delta = row["on_disk_gpkg_m2"] - row["orig_audit_rounded_m2"]
        reconstructed = (
            row["1_prior_json_6dec_rounding_m2"]
            + row["2_raw_fp_overlay_discrepancy_m2"]
            + row["3_1mm_snap_and_boundary_redistribution_m2"]
            + row["4_planar_face_classification_vs_1mm_set_m2"]
            + row["5_gpkg_serialization_m2"]
        )
        assert abs(direct_delta - reconstructed) < tol, (
            f"{cls_name}: residual {abs(direct_delta - reconstructed)} exceeds {tol}"
        )
        class_deltas[cls_name] = direct_delta

    # Verify sum of the 3 class deltas equals SUM_A3_A2_A1 delta at full IEEE-754 precision
    sum_three = (
        class_deltas["A3_P3"]
        + class_deltas["A2_P2_minus_P3"]
        + class_deltas["A1_P1_minus_P2_U_P3"]
    )
    assert abs(sum_three - class_deltas["SUM_A3_A2_A1"]) < tol

    # Reconstruct A1 exact 4-term set-theoretic identity + FP non-additivity diff
    a1_id = reconc["a1_set_identity_full_precision_m2"]
    a1_four_terms = (
        a1_id["Delta_P1_snap_m2"]
        + a1_id["minus_Delta_P2_snap_m2"]
        + a1_id["minus_Delta_P3_minus_P2_m2"]
        + a1_id["plus_Delta_P23_minus_P1_m2"]
    )
    fp_diff = a1_id["snap_a1_fp_non_additivity_m2"] - a1_id["raw_a1_fp_non_additivity_m2"]
    assert abs(fp_diff - a1_id["fp_non_additivity_diff_m2"]) < tol
    assert abs((a1_four_terms + fp_diff) - a1_id["exact_snap_minus_raw_A1_m2"]) < tol
    assert abs(
        a1_id["exact_snap_minus_raw_A1_m2"]
        - per_cls["A1_P1_minus_P2_U_P3"]["3_1mm_snap_and_boundary_redistribution_m2"]
    ) < tol

    # Reconstruct union delta vs sum-of-3-class-deltas difference (~12.664 m2)
    uvs = reconc["union_vs_sum_full_precision_m2"]
    direct_union_delta = uvs["derived_sum_m2"] - uvs["raw_union_exact_union_all_m2"]
    assert abs(direct_union_delta - uvs["derived_sum_minus_raw_union_r_all_u_m2"]) < tol
    gap = uvs["sum_of_3_reported_class_deltas_m2"] - direct_union_delta
    decomposed_gap = (
        uvs["raw_true_union_minus_raw_fp_sum_A3_A2_A1_m2"]
        + uvs["raw_fp_sum_minus_prior_json_rounded_sum_m2"]
    )
    assert abs(gap - decomposed_gap) < tol

    # Cross-check against local Audit 1.3.1 JSON when present on disk (gitignored in CI)
    if LOCAL_AUDIT_131_JSON.is_file():
        local_audit = json.loads(LOCAL_AUDIT_131_JSON.read_text(encoding="utf-8"))
        c1 = local_audit["check_1_zero_residual_delta_balance"]
        assert c1["max_arithmetic_residual_m2"] < tol
        for cls_name in ("A3_P3", "A2_P2_minus_P3", "A1_P1_minus_P2_U_P3", "SUM_A3_A2_A1"):
            assert c1["per_class_balance"][cls_name]["on_disk_gpkg_m2"] == per_cls[cls_name]["on_disk_gpkg_m2"]


def test_faces_000_topological_classification_and_ring_traceability() -> None:
    """Verify 820 (0,0,0) faces topology, 795/795 P1 ring match, and local per-face catalog."""
    payload = json.loads(OMBRONE_MANIFEST.read_text(encoding="utf-8"))

    # 4-level governance framework & binary-vs-geometric lineage distinction
    assert set(payload["normalization_governance_levels"]) == {
        "SOURCE_NESTING",
        "SNAPPED_MEMBERSHIP",
        "EXCLUSIVE_CLASSIFICATION",
        "TOPOLOGICAL_VALIDITY",
    }
    lineage = payload["sha256_lineage_note"]
    assert lineage["canonical_committed_artifact_sha256"] == payload["sha256"]
    assert "binary_identity_vs_geometric_equivalence" in lineage

    fc = payload["face_classification_summary"]
    unmapped = fc["unmapped_non_scenario_faces_000"]
    assert fc["orphan_unclassified_faces"] == 0
    assert (
        fc["classified_faces_total"] + unmapped["total_count"] + fc["dropped_zero_area_faces"]
        == fc["total_faces_generated"]
    )
    assert fc["A3_faces"] + fc["A2_faces"] + fc["A1_faces"] == fc["classified_faces_total"]

    cats = unmapped["topological_categories"]
    assert sum(c["count"] for c in cats.values()) == unmapped["total_count"] == 820
    assert (
        unmapped["all_inside_official_watershed_count"]
        + unmapped["outside_official_watershed_count"]
        == 820
    )
    ring_ver = unmapped["p1_ring_geometric_match_verification"]
    assert ring_ver["matched_faces_count"] == cats["1_SOURCE_INTERIOR_HOLE_OF_P1"]["count"] == 800
    assert ring_ver["distinct_p1_source_rings_matched"] == ring_ver["total_p1_source_interior_rings"] == 795
    assert ring_ver["min_geometric_overlap_ratio"] >= ring_ver["overlap_ratio_threshold"]
    assert ring_ver["all_matched_faces_verified_by_ring_intersection"] is True

    # Verify individual 820-row per-face ring catalog when present locally
    if LOCAL_FACES_000_CATALOG.is_file():
        cat_data = json.loads(LOCAL_FACES_000_CATALOG.read_text(encoding="utf-8"))
        rows = cat_data["faces"]
        assert len(rows) == 820
        assert all(r["inside_official_watershed"] is True for r in rows)
        p1_rows = [r for r in rows if r["topological_category"] == "1_SOURCE_INTERIOR_HOLE_OF_P1"]
        non_p1_rows = [r for r in rows if r["topological_category"] != "1_SOURCE_INTERIOR_HOLE_OF_P1"]
        assert len(p1_rows) == 800
        assert len(non_p1_rows) == 20
        assert all(
            r["matched_source_ring_id"] is not None
            and r["matched_source_ring_id"].startswith("P1_poly")
            and r["source_ring_geometric_overlap_ratio"] >= 0.999
            for r in p1_rows
        )
        assert all(r["matched_source_ring_id"] is None for r in non_p1_rows)


def test_transformation_registry_separates_historical_generator_reproduction_and_verifier() -> None:
    """Verify 4-stage chain, historical_generator vs reproduction vs verifier, and git commit hashes."""
    assert REGISTRY_PATH.is_file(), "Missing central config/transformation_registry.yaml"
    registry = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8"))
    sources = yaml.safe_load(SOURCES_PATH.read_text(encoding="utf-8"))["sources"]

    entries = registry.get("transformations", {})
    assert isinstance(entries, dict) and entries

    committed_derived_manifests = {
        str(p.relative_to(REPO_ROOT)).replace("\\", "/")
        for p in PROCESSED_DIR.rglob("*.manifest.json")
    }
    registered_derived_manifests = {
        spec["derived_product"]["derived_manifest"] for spec in entries.values()
    }
    assert committed_derived_manifests == registered_derived_manifests

    for reg_id, spec in entries.items():
        # Stage 1 & 2: official source + raw acquisition
        src = spec["official_source"]
        assert src["source_id"] in sources
        assert src["url"] and src["version"] and src["license"]
        raw = spec["raw_acquisition"]
        assert raw["raw_immutability"] is True and raw["size_bytes"] > 0
        raw_manifest = json.loads((REPO_ROOT / raw["raw_manifest"]).read_text(encoding="utf-8"))
        assert raw_manifest["sha256"] == raw["sha256"] == src["source_raw_sha256"]
        assert raw_manifest["acquired_at_utc"] == raw["acquired_at_utc"]
        assert raw_manifest.get("transformations") == []
        for clip_in in raw.get("clip_boundary_inputs", []):
            clip_manifest = json.loads((REPO_ROOT / clip_in["manifest"]).read_text(encoding="utf-8"))
            assert clip_manifest["sha256"] == clip_in["sha256"]

        # Stage 3: explicit separation of historical_generator, reproduction_implementation, and verifier
        tr = spec["versioned_transformation"]
        assert tr["algorithm_id"] and tr["algorithm_version"]

        hist = tr["historical_generator"]
        commit_sha = hist["generating_commit_sha"]
        assert len(commit_sha) == 40
        assert len(hist["canonical_lf_sha256"]) == 64
        assert hist["imported_generator_modules"]
        # Verify historical generator hashes directly against git commit history when commit is in local DB
        if _git_commit_present(commit_sha):
            assert _git_show_canonical_lf_sha256(commit_sha, hist["script"]) == hist["canonical_lf_sha256"], (
                f"{reg_id}: historical generator script hash mismatch vs git commit {commit_sha[:7]}"
            )
            for mod_entry in hist["imported_generator_modules"]:
                assert (
                    _git_show_canonical_lf_sha256(commit_sha, mod_entry["path"])
                    == mod_entry["canonical_lf_sha256"]
                ), f"{reg_id}: historical module hash mismatch for {mod_entry['path']} in {commit_sha[:7]}"

        repro = tr["reproduction_implementation"]
        repro_script = REPO_ROOT / repro["script"]
        assert repro_script.is_file()
        assert _canonical_lf_sha256(repro_script) == repro["canonical_lf_sha256"]
        for mod_entry in repro["imported_modules"]:
            mod_path = REPO_ROOT / mod_entry["path"]
            assert mod_path.is_file()
            assert _canonical_lf_sha256(mod_path) == mod_entry["canonical_lf_sha256"]
        if repro["same_as_historical_generator"]:
            assert repro["canonical_lf_sha256"] == hist["canonical_lf_sha256"]
        else:
            assert repro["canonical_lf_sha256"] != hist["canonical_lf_sha256"]
            assert repro.get("note")

        ver = tr["verifier"]
        assert ver["modifies_geopackage"] is False
        assert ver["script"] != hist["script"]
        ver_script = REPO_ROOT / ver["script"]
        assert ver_script.is_file()
        assert _canonical_lf_sha256(ver_script) == ver["canonical_lf_sha256"]

        assert tr["parameters"]["crs"] == "EPSG:3035"
        assert tr["parameters"]["geometric_precision"]
        deps = tr["environment"]["dependency_versions"]
        for dep_key in ("python", "geopandas", "shapely", "geos", "pyproj", "pyogrio"):
            assert deps.get(dep_key)

        # Stage 4: derived product
        der = spec["derived_product"]
        der_manifest = json.loads((REPO_ROOT / der["derived_manifest"]).read_text(encoding="utf-8"))
        assert der_manifest["sha256"] == der["sha256"]
        assert der["crs"] == "EPSG:3035" and der["size_bytes"] > 0
        assert der["acceptance_criteria_results"]["overall_status"].startswith("PASS")
        assert der["limits_and_scope"]["dataset_verified"] is False
        assert der["limits_and_scope"]["scientific_data_or_model_approved"] is False


def test_gate12_three_tier_status_model_present_for_both_basins() -> None:
    """Verify Gate 1.2 tracks ACQUISITION_COMPLETE, SERIES_QUALITY_AUDITED, STATION_METADATA_VALIDATED."""
    src_text = GATE12_SCRIPT.read_text(encoding="utf-8")
    for tier in (
        "ACQUISITION_COMPLETE",
        "SERIES_QUALITY_AUDITED",
        "STATION_METADATA_VALIDATED",
        "independent_from_other_pilot_basin",
    ):
        assert tier in src_text


def test_planar_partition_reproducible_order_invariant_and_preserves_multipart_and_holes() -> None:
    """Geospatial reproducibility test: determinism, order-invariance, multipart, holes, and slivers."""
    pytest.importorskip("shapely")
    pytest.importorskip("geopandas")
    from shapely.geometry import Polygon

    spec = importlib.util.spec_from_file_location("ombrone_derive_mod", OMBRONE_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    hole = [(40.0, 40.0), (60.0, 40.0), (60.0, 60.0), (40.0, 60.0), (40.0, 40.0)]
    p1_main = Polygon(
        [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0), (0.0, 0.0)],
        holes=[hole],
    )
    p1_island = Polygon([(150.0, 0.0), (180.0, 0.0), (180.0, 30.0), (150.0, 30.0)])

    p2_main = Polygon(
        [(10.0, 0.0), (90.0, 0.0), (90.0, 90.0), (10.0, 90.0), (10.0, 0.0)],
        holes=[hole],
    )
    p2_sliver_edge = Polygon([(99.9999, 10.0), (100.0007, 10.0), (100.0007, 20.0), (99.9999, 20.0)])
    p2_island = Polygon([(155.0, 5.0), (175.0, 5.0), (175.0, 25.0), (155.0, 25.0)])

    p3_part_a = Polygon([(15.0, 15.0), (35.0, 15.0), (35.0, 35.0), (15.0, 35.0)])
    p3_part_b = Polygon([(160.0, 10.0), (170.0, 10.0), (170.0, 20.0), (160.0, 20.0)])

    parts_fwd = {
        "P3": [p3_part_a, p3_part_b],
        "P2": [p2_main, p2_sliver_edge, p2_island],
        "P1": [p1_main, p1_island],
    }
    parts_rev = {k: list(reversed(v)) for k, v in parts_fwd.items()}

    run_1 = mod.derive_exclusive_planar_partition(parts_fwd, grid_size_m=0.001)
    run_2 = mod.derive_exclusive_planar_partition(parts_fwd, grid_size_m=0.001)
    run_rev = mod.derive_exclusive_planar_partition(parts_rev, grid_size_m=0.001)

    for run in (run_1, run_2, run_rev):
        fc = run["face_classification"]
        assert run["disjointness"]["invalid_geometries_count"] == 0
        assert run["disjointness"]["total_inter_band_overlap_m2"] == 0.0
        assert fc["orphan_unclassified_faces"] == 0
        assert fc["exhaustive_accounting_verified"] is True
        assert fc["excluded_exterior_hole_faces"] == 1
        assert fc["excluded_exterior_hole_overlap_with_scenarios_m2"] == 0.0
        assert mod._part_count(run["geometries"]["A3_P3"]) == 2
        assert abs(run["areas_m2"]["sum_derived"] - run["areas_m2"]["union_derived_bands"]) < 1e-6

    for other in (run_2, run_rev):
        assert (
            run_1["face_classification"]["total_faces_generated"]
            == other["face_classification"]["total_faces_generated"]
        )
        for band in ("A3_P3", "A2_P2_minus_P3", "A1_P1_minus_P2_U_P3", "sum_derived"):
            assert abs(run_1["areas_m2"][band] - other["areas_m2"][band]) < 1e-6
