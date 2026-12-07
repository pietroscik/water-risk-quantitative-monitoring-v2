"""Reproducibility, face-classification, and central transformation registry tests.

Pure-Python tests execute in all CI environments (Python 3.11-3.13 without geospatial extras);
geospatial Shapely partition tests run whenever `shapely` is available in the environment.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
from pathlib import Path

import pytest
import yaml

from water_risk.validation.face_classification import (
    ASSIGNABLE_EXCLUSIVE_BANDS,
    TRUTH_TABLE_LABELS,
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


def test_face_classification_truth_table_is_exhaustive_and_deterministic() -> None:
    """All 8 boolean combinations of (in_p3, in_p2, in_p1) map deterministically with zero orphans."""
    assert len(TRUTH_TABLE_LABELS) == 8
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
            assert assigned == "EXCLUDED_EXTERIOR_HOLE"
            assert assigned not in ASSIGNABLE_EXCLUSIVE_BANDS

    # Deterministic across repeated queries in reversed order
    for key in reversed(list(seen)):
        assert classify_face_membership(*key) == seen[key]


def test_ispra_ombrone_derived_manifest_has_all_required_metadata() -> None:
    """Verify the Ombrone 1mm derived manifest includes all required provenance & audit fields."""
    assert OMBRONE_MANIFEST.is_file()
    payload = json.loads(OMBRONE_MANIFEST.read_text(encoding="utf-8"))

    assert len(payload["sha256"]) == 64
    assert isinstance(payload["size_bytes"], int) and payload["size_bytes"] > 0
    assert payload["crs"] == "EPSG:3035"
    assert payload["source_version"] == "ISPRA v. 5.0 – 2020"
    assert payload["precision_grid_m"] == 0.001
    assert "set_precision" in payload["algorithm"]
    assert "unary_union" in payload["algorithm"]
    assert "polygonize" in payload["algorithm"]
    assert "A3 = P3" in payload["exclusivity_rule"]

    raw_manifest = REPO_ROOT / f"{payload['source_raw_rel_path']}.manifest.json"
    assert raw_manifest.is_file()
    raw_payload = json.loads(raw_manifest.read_text(encoding="utf-8"))
    assert payload["source_raw_sha256"] == raw_payload["sha256"]

    fc = payload["face_classification_summary"]
    assert fc["orphan_unclassified_faces"] == 0
    assert (
        fc["classified_faces_total"]
        + fc["excluded_exterior_hole_faces"]
        + fc["dropped_zero_area_faces"]
        == fc["total_faces_generated"]
    )
    assert fc["A3_faces"] + fc["A2_faces"] + fc["A1_faces"] == fc["classified_faces_total"]

    areas = payload["area_comparison_km2"]
    for band in ("A3_P3", "A2_P2_minus_P3", "A1_P1_minus_P2_U_P3"):
        assert areas[band]["before"] > 0
        assert areas[band]["after"] > 0
        assert "delta_m2" in areas[band]
    assert areas["union_raw_floating_point"] > 0
    assert areas["union_derived_sum"] > 0

    acc = payload["acceptance_criteria"]
    assert acc["overall_status"] == "PASS"
    assert acc["observed"]["invalid_geometries_count"] == 0
    assert acc["observed"]["total_inter_band_overlap_m2"] == 0.0
    assert acc["observed"]["orphan_unclassified_faces"] == 0


def test_transformation_registry_covers_all_derived_manifests_and_verifies_chain() -> None:
    """Every derived manifest under data/processed must have a verifiable 4-stage registry chain."""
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
    assert committed_derived_manifests == registered_derived_manifests, (
        f"Derived manifest registry mismatch: committed={sorted(committed_derived_manifests)} "
        f"vs registered={sorted(registered_derived_manifests)}"
    )

    for reg_id, spec in entries.items():
        # Stage 1: Official source
        src = spec["official_source"]
        assert src["source_id"] in sources, f"{reg_id}: unknown source_id {src['source_id']}"
        assert src["url"] and src["version"] and src["license"]
        assert len(src["source_raw_sha256"]) == 64

        # Stage 2: Raw acquisition
        raw = spec["raw_acquisition"]
        assert raw["raw_immutability"] is True
        assert raw["size_bytes"] > 0
        raw_manifest_path = REPO_ROOT / raw["raw_manifest"]
        assert raw_manifest_path.is_file(), f"{reg_id}: missing raw manifest {raw['raw_manifest']}"
        raw_manifest = json.loads(raw_manifest_path.read_text(encoding="utf-8"))
        assert raw_manifest["sha256"] == raw["sha256"] == src["source_raw_sha256"]
        assert raw_manifest["acquired_at_utc"] == raw["acquired_at_utc"]
        assert raw_manifest.get("transformations") == []

        for clip_in in raw.get("clip_boundary_inputs", []):
            clip_manifest_path = REPO_ROOT / clip_in["manifest"]
            assert clip_manifest_path.is_file()
            clip_manifest = json.loads(clip_manifest_path.read_text(encoding="utf-8"))
            assert clip_manifest["sha256"] == clip_in["sha256"]

        # Stage 3: Versioned transformation
        tr = spec["versioned_transformation"]
        script_path = REPO_ROOT / tr["script"]
        assert script_path.is_file(), f"{reg_id}: missing script {tr['script']}"
        assert tr["rule_id"] and tr["algorithm"] and tr["parameters"] and tr["environment"]

        # Stage 4: Derived product & governance limits
        der = spec["derived_product"]
        der_manifest_path = REPO_ROOT / der["derived_manifest"]
        assert der_manifest_path.is_file(), f"{reg_id}: missing derived manifest"
        der_manifest = json.loads(der_manifest_path.read_text(encoding="utf-8"))
        assert der_manifest["sha256"] == der["sha256"]
        assert der["crs"] == "EPSG:3035"
        assert der["size_bytes"] > 0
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

    # Synthetic multi-part nested polygons with an interior dry-island hole and sub-mm boundary jitter
    hole = [(40.0, 40.0), (60.0, 40.0), (60.0, 60.0), (40.0, 60.0), (40.0, 40.0)]
    p1_main = Polygon(
        [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0), (0.0, 0.0)],
        holes=[hole],
    )
    p1_island = Polygon([(150.0, 0.0), (180.0, 0.0), (180.0, 30.0), (150.0, 30.0)])

    # P2 sits inside P1 except a +0.0007 m sub-mm protrusion on one edge after 1mm snap
    p2_main = Polygon(
        [(10.0, 0.0), (90.0, 0.0), (90.0, 90.0), (10.0, 90.0), (10.0, 0.0)],
        holes=[hole],
    )
    p2_sliver_edge = Polygon([(99.9999, 10.0), (100.0007, 10.0), (100.0007, 20.0), (99.9999, 20.0)])
    p2_island = Polygon([(155.0, 5.0), (175.0, 5.0), (175.0, 25.0), (155.0, 25.0)])

    # P3 sits inside P2 (two disjoint parts)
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
        # Dry-island hole (40..60)^2 = 400 m2 explicitly excluded with 0 overlap
        assert fc["excluded_exterior_hole_faces"] == 1
        assert fc["excluded_exterior_hole_overlap_with_scenarios_m2"] == 0.0
        # Multipart components preserved (A3 has 2 disjoint polygons)
        assert mod._part_count(run["geometries"]["A3_P3"]) == 2
        # Union conservation
        assert abs(run["areas_m2"]["sum_derived"] - run["areas_m2"]["union_derived_bands"]) < 1e-6

    # Determinism (run 1 vs run 2) and order-invariance (run 1 vs reversed order)
    for other in (run_2, run_rev):
        assert (
            run_1["face_classification"]["total_faces_generated"]
            == other["face_classification"]["total_faces_generated"]
        )
        for band in ("A3_P3", "A2_P2_minus_P3", "A1_P1_minus_P2_U_P3", "sum_derived"):
            assert abs(run_1["areas_m2"][band] - other["areas_m2"][band]) < 1e-6
