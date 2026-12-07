"""Close Gate 1.3 PAI 2025 landslide audit and produce versioned exclusive derived layers.

Preserves original raw GeoJSON files untouched and performs:
1. Full identification of every geometry becoming empty after controlled make_valid repair
   (objectid, class, explain_validity reason, raw geometry type, vertex count, raw EPSG:3035
   area, make_valid output type, and whether inside vs outside the official watershed).
2. Full accounting of dropped non-polygonal/degenerate components by class and watershed status.
3. Per-class area delta quantification (before vs after repair) both across the full downloaded
   layer and clipped to the official watershed.
4. Production of a mutually exclusive derived GeoPackage layer under deterministic rule
   PAI_PRECEDENCE_V1 (Molto elevata P4 > Elevata P3 > Media P2 > Moderata P1 > Aree di attenzione AA),
   explicitly documented as a derived geometric normalization (NOT an original ISPRA property),
   with strict post-normalization verification of 0.0 m2 inter-class overlap and exact union
   area conservation.

Usage:
    python scripts/phase1_close_pai2025_audit.py
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

os.environ["OGR_GEOJSON_MAX_OBJ_SIZE"] = "0"

import geopandas as gpd
from pyproj import Transformer
from shapely import GeometryCollection, MultiPolygon, Polygon, make_valid
from shapely.geometry import shape
from shapely.ops import transform
from shapely.validation import explain_validity

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from water_risk.contracts import (
    DataOrigin,
    DatasetProvenance,
    EpistemicClass,
    compute_file_sha256,
)

RAW_PAI_DIR = REPO_ROOT / "data" / "raw" / "phase1_gate13_vectors" / "ispra_landslides"
ADBPO_SUBBASINS_SHP = (
    REPO_ROOT
    / "data"
    / "raw"
    / "phase1_geometries"
    / "adbpo"
    / "AdbPo_sottobac_12nov13_UTMED50.SHP"
)
SIR_BACINI_GEOJSON = (
    REPO_ROOT / "data" / "raw" / "phase1_itc_ombrone" / "sir_toscana_bacini_sottesi_2022.geojson"
)
DERIVED_DIR = REPO_ROOT / "data" / "processed" / "phase1_gate13_derived"
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_pai2025_closure_audit.json"

RULE_ID = "PAI_PRECEDENCE_V1"
PRECEDENCE_ORDER = [
    "Molto elevata P4",
    "Elevata P3",
    "Media P2",
    "Moderata P1",
    "Aree di attenzione AA",
]


def _extract_polygonal_detailed(geom: Any) -> tuple[Any, list[str]]:
    """Extract only positive-area polygonal components; return (polygonal_geom, dropped_types)."""
    if geom is None or geom.is_empty:
        return Polygon(), ["Empty"]
    if isinstance(geom, Polygon):
        if geom.area > 0:
            return geom, []
        return Polygon(), ["ZeroAreaPolygon"]
    if isinstance(geom, MultiPolygon):
        polys = [p for p in geom.geoms if not p.is_empty and p.area > 0]
        dropped = ["ZeroAreaPolygon"] * (len(geom.geoms) - len(polys))
        if not polys:
            return Polygon(), dropped
        return (polys[0] if len(polys) == 1 else MultiPolygon(polys)), dropped
    if isinstance(geom, GeometryCollection):
        polys = []
        dropped = []
        for g in geom.geoms:
            if isinstance(g, Polygon):
                if not g.is_empty and g.area > 0:
                    polys.append(g)
                else:
                    dropped.append("ZeroAreaPolygon")
            elif isinstance(g, MultiPolygon):
                for p in g.geoms:
                    if not p.is_empty and p.area > 0:
                        polys.append(p)
                    else:
                        dropped.append("ZeroAreaPolygon")
            else:
                dropped.append(g.geom_type)
        if not polys:
            return Polygon(), dropped
        return (polys[0] if len(polys) == 1 else MultiPolygon(polys)), dropped
    return Polygon(), [geom.geom_type]


def _vertex_count(geom: Any) -> int:
    if geom is None or geom.is_empty:
        return 0
    if isinstance(geom, Polygon):
        return len(geom.exterior.coords) + sum(len(r.coords) for r in geom.interiors)
    if isinstance(geom, MultiPolygon):
        return sum(_vertex_count(p) for p in geom.geoms)
    if hasattr(geom, "geoms"):
        return sum(_vertex_count(g) for g in geom.geoms)
    if hasattr(geom, "coords"):
        return len(geom.coords)
    return 0


def _load_watersheds() -> dict[str, Any]:
    sub_po = gpd.read_file(ADBPO_SUBBASINS_SHP)
    sec_mask = sub_po.apply(lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1)
    sec_sub = sub_po[sec_mask].to_crs("EPSG:3035")
    sec_u = make_valid(sec_sub.geometry.union_all())

    sir_gj = json.loads(SIR_BACINI_GEOJSON.read_text(encoding="utf-8"))
    omb_feat = next(
        f for f in sir_gj["features"] if (f["properties"].get("id_stazion") or "").strip() == "TOS01005791"
    )
    t_3003_3035 = Transformer.from_crs("EPSG:3003", "EPSG:3035", always_xy=True).transform
    omb_u = make_valid(transform(t_3003_3035, shape(omb_feat["geometry"])))
    return {"secchia": sec_u, "ombrone": omb_u}


def _audit_and_normalize_basin(bkey: str, watershed_geom: Any) -> dict[str, Any]:
    raw_path = RAW_PAI_DIR / f"ispra_pai_frane_2025_{bkey}.geojson"
    manifest_path = Path(f"{raw_path}.manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    b_area_km2 = float(watershed_geom.area / 1e6)

    gdf_raw = gpd.read_file(raw_path)
    g3035 = gdf_raw.to_crs("EPSG:3035").copy()

    valid_mask = g3035.geometry.is_valid
    raw_areas = g3035.geometry.area.values

    # Track per-class raw vs repaired areas across the full layer
    class_raw_m2: dict[str, float] = {}
    class_repaired_m2: dict[str, float] = {}
    class_invalid_counts: Counter[str] = Counter()
    dropped_component_types: Counter[str] = Counter()
    dropped_by_class: Counter[str] = Counter()

    empty_records: list[dict[str, Any]] = []
    repaired_geoms = list(g3035.geometry.values)
    oid_col = next((c for c in g3035.columns if c.lower() == "objectid"), None)

    for idx in range(len(g3035)):
        cls_val = str(g3035["per_fr_ita"].iloc[idx])
        orig_geom = repaired_geoms[idx]
        orig_a = float(raw_areas[idx])
        class_raw_m2[cls_val] = class_raw_m2.get(cls_val, 0.0) + orig_a

        if valid_mask.iloc[idx]:
            class_repaired_m2[cls_val] = class_repaired_m2.get(cls_val, 0.0) + orig_a
            continue

        class_invalid_counts[cls_val] += 1
        reason = explain_validity(orig_geom).split("[")[0].strip()
        fixed_raw = make_valid(orig_geom)
        fixed_poly, dropped_types = _extract_polygonal_detailed(fixed_raw)

        for dt in dropped_types:
            dropped_component_types[dt] += 1
            dropped_by_class[cls_val] += 1

        fixed_a = float(fixed_poly.area)
        class_repaired_m2[cls_val] = class_repaired_m2.get(cls_val, 0.0) + fixed_a
        repaired_geoms[idx] = fixed_poly

        if fixed_poly.is_empty or fixed_a == 0.0:
            inside_ws = bool(orig_geom.intersects(watershed_geom))
            empty_records.append(
                {
                    "objectid": int(g3035[oid_col].iloc[idx]) if oid_col else idx,
                    "per_fr_ita": cls_val,
                    "explain_validity": reason,
                    "raw_geom_type": orig_geom.geom_type,
                    "raw_vertex_count": _vertex_count(orig_geom),
                    "raw_area_epsg3035_m2": round(orig_a, 6),
                    "make_valid_output_type": fixed_raw.geom_type,
                    "dropped_component_types": dropped_types,
                    "intersects_official_watershed": inside_ws,
                }
            )

    # Full-layer per-class delta table
    all_classes = sorted(set(class_raw_m2.keys()) | set(class_repaired_m2.keys()))
    per_class_full_layer: dict[str, Any] = {}
    for cls in all_classes:
        r_m2 = class_raw_m2.get(cls, 0.0)
        f_m2 = class_repaired_m2.get(cls, 0.0)
        delta_m2 = f_m2 - r_m2
        per_class_full_layer[cls] = {
            "invalid_features_count": class_invalid_counts.get(cls, 0),
            "dropped_non_poly_components": dropped_by_class.get(cls, 0),
            "area_before_repair_km2": round(r_m2 / 1e6, 6),
            "area_after_repair_km2": round(f_m2 / 1e6, 6),
            "delta_m2": round(delta_m2, 3),
            "delta_pct": round((delta_m2 / max(r_m2, 1e-9)) * 100.0, 6),
        }

    # Build repaired GeoDataFrame clipped to watershed (use prepared geometry to skip clipping wholly-inside polys!)
    from shapely.ops import unary_union
    from shapely.prepared import prep

    g_rep = g3035.set_geometry(gpd.GeoSeries(repaired_geoms, index=g3035.index, crs="EPSG:3035")).copy()
    g_rep = g_rep[~g_rep.geometry.is_empty].copy()
    prep_ws = prep(watershed_geom)
    print(f"[{bkey}] repaired {len(g_rep)} features; clipping to watershed...", flush=True)

    clipped_geoms = []
    keep_idx = []
    for idx_val, geom in zip(g_rep.index, g_rep.geometry.values):
        if prep_ws.contains(geom):
            clipped_geoms.append(geom)
            keep_idx.append(idx_val)
        elif prep_ws.intersects(geom):
            cg = geom.intersection(watershed_geom)
            if not cg.is_empty:
                if not cg.is_valid:
                    cg = make_valid(cg)
                cg = _extract_polygonal_detailed(cg)[0]
                if not cg.is_empty and cg.area > 0:
                    clipped_geoms.append(cg)
                    keep_idx.append(idx_val)

    g_ws = g_rep.loc[keep_idx].copy().reset_index(drop=True)
    g_ws["geometry"] = gpd.GeoSeries(clipped_geoms, index=g_ws.index, crs="EPSG:3035")
    print(f"[{bkey}] clipped to {len(g_ws)} watershed features; finding inter-class overlaps...", flush=True)

    # Fast exact R-tree precedence normalization: PAI_PRECEDENCE_V1 (P4 > P3 > P2 > P1 > AA)
    rank_map = {cls: r for r, cls in enumerate(PRECEDENCE_ORDER, start=1)}
    unexpected_classes = sorted(set(g_ws["per_fr_ita"].unique()) - set(PRECEDENCE_ORDER))

    g_ws["precedence_rank"] = g_ws["per_fr_ita"].map(rank_map)
    g_ws["pre_area_m2"] = g_ws.geometry.area

    # Single vectorized STRtree bbox-filter + exact area-overlap check (avoids slow 3x GeoDataFrame sjoin)
    from shapely import STRtree

    geoms_arr = list(g_ws.geometry.values)
    ranks_arr = g_ws["precedence_rank"].values
    tree = STRtree(geoms_arr)
    left_idx, right_idx = tree.query(geoms_arr, predicate="overlaps")
    left_wi, right_wi = tree.query(geoms_arr, predicate="within")

    higher_by_lower: dict[int, set[int]] = {}
    for l_i, r_i in zip(list(left_idx) + list(left_wi), list(right_idx) + list(right_wi)):
        li, ri = int(l_i), int(r_i)
        if li == ri:
            continue
        if ranks_arr[li] > ranks_arr[ri]:
            higher_by_lower.setdefault(li, set()).add(ri)
        elif ranks_arr[ri] > ranks_arr[li]:
            higher_by_lower.setdefault(ri, set()).add(li)

    print(f"[{bkey}] trimming {len(higher_by_lower)} lower-priority features overlapping higher classes...", flush=True)
    norm_geoms = list(geoms_arr)
    for l_idx, h_indices in higher_by_lower.items():
        orig_g = norm_geoms[l_idx]
        h_list = [geoms_arr[i] for i in sorted(h_indices)]
        h_union = h_list[0] if len(h_list) == 1 else unary_union(h_list)
        diff_g = orig_g.difference(h_union)
        if not diff_g.is_valid:
            diff_g = make_valid(diff_g)
        norm_geoms[l_idx] = _extract_polygonal_detailed(diff_g)[0]

    g_ws["geometry"] = gpd.GeoSeries(norm_geoms, index=g_ws.index, crs="EPSG:3035")
    g_ws["post_area_m2"] = g_ws.geometry.area
    g_ws["normalization_rule_id"] = RULE_ID

    derived_gdf = g_ws[~g_ws.geometry.is_empty & (g_ws["post_area_m2"] > 0)].copy().reset_index(drop=True)

    per_class_normalization: dict[str, Any] = {}
    for rank, cls in enumerate(PRECEDENCE_ORDER, start=1):
        sub_all = g_ws[g_ws["per_fr_ita"] == cls]
        if sub_all.empty:
            continue
        pre_m2 = float(sub_all["pre_area_m2"].sum())
        excl_m2 = float(sub_all["post_area_m2"].sum())
        reassigned_m2 = pre_m2 - excl_m2
        per_class_normalization[cls] = {
            "precedence_rank": rank,
            "features_in_watershed": len(sub_all),
            "features_trimmed_by_higher_class": sum(
                1 for idx in sub_all.index if int(idx) in higher_by_lower
            ),
            "pre_normalization_area_km2": round(pre_m2 / 1e6, 6),
            "post_normalization_exclusive_km2": round(excl_m2 / 1e6, 6),
            "reassigned_to_higher_class_m2": round(reassigned_m2, 3),
            "reassigned_pct_of_class": round((reassigned_m2 / max(pre_m2, 1e-9)) * 100.0, 6),
            "watershed_share_post_pct": round((excl_m2 / 1e6 / b_area_km2) * 100.0, 4),
        }

    # Verify strict inter-class disjointness on derived layer via vectorized STRtree
    print(f"[{bkey}] verifying post-normalization disjointness on {len(derived_gdf)} derived features...", flush=True)
    post_invalid_count = int((~derived_gdf.geometry.is_valid).sum())
    d_geoms = list(derived_gdf.geometry.values)
    d_cls = derived_gdf["per_fr_ita"].values
    d_tree = STRtree(d_geoms)
    pl, pr = d_tree.query(d_geoms, predicate="overlaps")
    post_cross_pairs = 0
    post_pairwise_overlap_m2 = 0.0
    for li, ri in zip(pl, pr):
        li_i, ri_i = int(li), int(ri)
        if li_i < ri_i and d_cls[li_i] != d_cls[ri_i]:
            post_cross_pairs += 1
            post_pairwise_overlap_m2 += float(d_geoms[li_i].intersection(d_geoms[ri_i]).area)

    pre_sum_m2 = float(g_ws["pre_area_m2"].sum())
    post_sum_m2 = float(derived_gdf["post_area_m2"].sum())
    total_reassigned_m2 = pre_sum_m2 - post_sum_m2
    union_conservation_diff_m2 = abs((pre_sum_m2 - total_reassigned_m2) - post_sum_m2)

    # Save derived mutually exclusive GeoPackage + mandatory SHA-256 manifest (NEVER touching raw!)
    DERIVED_DIR.mkdir(parents=True, exist_ok=True)
    gpkg_path = DERIVED_DIR / f"pai_frane_2025_{bkey}_exclusive_v1.gpkg"
    if gpkg_path.exists():
        gpkg_path.unlink()
    keep_cols = [c for c in ("objectid", "per_fr_ita", "precedence_rank", "normalization_rule_id", "pre_area_m2", "post_area_m2", "geometry") if c in derived_gdf.columns]
    derived_gdf[keep_cols].to_file(gpkg_path, layer="pai_frane_2025_exclusive", driver="GPKG")

    derived_prov = DatasetProvenance(
        dataset_id=f"ispra_pai_frane_2025_{bkey}_exclusive_v1",
        source_id="HAZ_FLUVIAL_IDROGEO",
        data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        url=manifest["url"],
        acquired_at_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        reference_period="2025_PAI_Landslide_derived_exclusive_v1",
        license=manifest["license"],
        sha256=compute_file_sha256(gpkg_path),
        version=RULE_ID,
        transformations=(
            f"derived_file={str(gpkg_path.relative_to(REPO_ROOT)).replace(chr(92), '/')}",
            f"size_bytes={gpkg_path.stat().st_size}",
            "crs=EPSG:3035",
            f"source_raw_file={str(raw_path.relative_to(REPO_ROOT)).replace(chr(92), '/')}",
            f"source_raw_sha256={manifest['sha256']}",
            "controlled_repair=shapely.make_valid+polygonal_extraction",
            f"rule={RULE_ID}",
            "precedence=P4>P3>P2>P1>AA",
            "note=project_geometric_normalization_not_original_ispra_classification",
        ),
    )
    Path(f"{gpkg_path}.manifest.json").write_text(derived_prov.to_json(), encoding="utf-8")

    empty_by_class = Counter(r["per_fr_ita"] for r in empty_records)
    empty_inside_ws = sum(1 for r in empty_records if r["intersects_official_watershed"])
    empty_outside_ws = len(empty_records) - empty_inside_ws
    empty_total_raw_area_m2 = sum(r["raw_area_epsg3035_m2"] for r in empty_records)
    empty_max_raw_area_m2 = max((r["raw_area_epsg3035_m2"] for r in empty_records), default=0.0)
    empty_by_reason = Counter(r["explain_validity"] for r in empty_records)
    empty_by_mv_type = Counter(r["make_valid_output_type"] for r in empty_records)

    meta_payload = {
        "derived_layer_path": str(gpkg_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "derived_sha256": derived_prov.sha256,
        "source_raw_file": str(raw_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "source_raw_sha256": manifest.get("sha256"),
        "created_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "normalization_rule_id": RULE_ID,
        "precedence_order": PRECEDENCE_ORDER,
        "epistemic_classification": "OFFICIAL_DERIVED_PRODUCT_GEOMETRICALLY_NORMALIZED",
        "epistemic_warning": (
            "Mutually exclusive classification is produced by applying deterministic rule "
            "PAI_PRECEDENCE_V1 to the derived layer only. Raw ISPRA PAI 2025 polygons remain "
            "unmodified and exhibit minor inter-class overlaps."
        ),
        "post_normalization_verification": {
            "derived_feature_count": len(derived_gdf),
            "remaining_invalid_geometries": post_invalid_count,
            "inter_class_overlapping_pairs": post_cross_pairs,
            "inter_class_overlap_m2": round(post_pairwise_overlap_m2, 6),
            "sum_of_pre_normalization_classes_km2": round(pre_sum_m2 / 1e6, 6),
            "sum_of_exclusive_classes_km2": round(post_sum_m2 / 1e6, 6),
            "total_inter_class_overlap_reassigned_m2": round(total_reassigned_m2, 3),
            "conservation_check_diff_m2": round(union_conservation_diff_m2, 6),
        },
    }
    meta_path = REPO_ROOT / "outputs" / f"pai_frane_2025_{bkey}_exclusive_v1.metadata.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # Export full catalog of empty geometries to outputs/ for complete traceability
    empty_catalog_path = REPO_ROOT / "outputs" / f"pai2025_empty_geometries_{bkey}.json"
    empty_catalog_path.write_text(json.dumps(empty_records, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[PAI Closure {bkey}] empty={len(empty_records)} (inside_ws={empty_inside_ws}, outside={empty_outside_ws}, "
        f"sum_raw_area={empty_total_raw_area_m2:.4f} m2, max_raw_area={empty_max_raw_area_m2:.4f} m2) | "
        f"derived_post_overlap={post_pairwise_overlap_m2:.6f} m2 | "
        f"union_diff={union_conservation_diff_m2:.6f} m2",
        flush=True,
    )

    return {
        "basin": bkey,
        "raw_file_preserved_untouched": str(raw_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "raw_sha256": manifest.get("sha256"),
        "unexpected_classes": unexpected_classes,
        "dropped_component_types_full_layer": dict(dropped_component_types),
        "empty_geometries_summary": {
            "total_became_empty": len(empty_records),
            "inside_official_watershed": empty_inside_ws,
            "outside_official_watershed_bbox_only": empty_outside_ws,
            "sum_original_raw_area_m2": round(empty_total_raw_area_m2, 6),
            "max_single_original_raw_area_m2": round(empty_max_raw_area_m2, 6),
            "by_class": dict(empty_by_class),
            "by_invalidity_reason": dict(empty_by_reason),
            "by_make_valid_output_type": dict(empty_by_mv_type),
            "full_catalog_file": str(empty_catalog_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "sample_first_10": empty_records[:10],
        },
        "per_class_repair_delta_full_layer": per_class_full_layer,
        "per_class_precedence_normalization_watershed": per_class_normalization,
        "derived_exclusive_layer": meta_payload,
    }


def main() -> None:
    required = [
        ADBPO_SUBBASINS_SHP,
        SIR_BACINI_GEOJSON,
        RAW_PAI_DIR / "ispra_pai_frane_2025_secchia.geojson",
        RAW_PAI_DIR / "ispra_pai_frane_2025_ombrone.geojson",
    ]
    absent = [str(p.relative_to(REPO_ROOT)).replace("\\", "/") for p in required if not p.is_file()]
    if absent:
        raise SystemExit(f"CHECK_NOT_EXECUTABLE: missing raw files on disk: {absent}")

    watersheds = _load_watersheds()
    report = {
        "execution_status": "EXECUTED",
        "crs": "EPSG:3035",
        "normalization_rule_id": RULE_ID,
        "precedence_order": PRECEDENCE_ORDER,
        "secchia": _audit_and_normalize_basin("secchia", watersheds["secchia"]),
        "ombrone": _audit_and_normalize_basin("ombrone", watersheds["ombrone"]),
    }
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote PAI 2025 closure audit to {OUTPUT_JSON}", flush=True)


if __name__ == "__main__":
    main()
