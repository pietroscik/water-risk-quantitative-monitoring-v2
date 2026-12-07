"""Rigorous Gate 1.3 geometric, topological, and semantic audit (EPSG:3035).

Performs four mandatory audits without any exposure valuation or risk modeling:
1. ISTAT 2021 census sections (Secchia ITB & Ombrone ITC):
   - Full basin coverage, uncovered gaps, pairwise overlaps, duplicate IDs/geometries,
     and invalid geometry repair audit (before/after area & component changes).
   - Detailed boundary-split audit for census sections cut by watershed divides
     (strictly labeled as boundary-sensitivity diagnostics; never allocated to ASIA).
2. ISPRA PAI 2025 landslides (Secchia ITB & Ombrone ITC):
   - Controlled geometry repair (shapely.make_valid + polygonal extraction) with
     exact invalidity taxonomy, dropped non-polygonal component counts, and
     before/after area deltas.
   - Exact inter-class and intra-class overlap measurements (reporting non-zero
     residual overlaps transparently, e.g., ~0.0002 km2 on Ombrone).
3. Hydraulic flood hazard vectors (ARPAE PGRA 2026 on Secchia & ISPRA v4.0 on both):
   - Attribute/schema inspection (classes, years, drainage network types, etc.)
     plus exact pairwise geometric intersections (P3∩P2, P3∩P1, P2∩P1, P3∪P2∪P1)
     so class semantics are verified geometrically and against official metadata,
     never inferred from area totals alone.

Usage:
    python scripts/phase1_audit_gate13_geometry.py
"""

from __future__ import annotations

import json
import os
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

os.environ["OGR_GEOJSON_MAX_OBJ_SIZE"] = "0"

import geopandas as gpd
import pandas as pd
from pyproj import Transformer
from shapely import GeometryCollection, MultiPolygon, Polygon, make_valid
from shapely.geometry import box as shapely_box
from shapely.geometry import shape
from shapely.ops import transform
from shapely.validation import explain_validity

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_VEC_DIR = REPO_ROOT / "data" / "raw" / "phase1_gate13_vectors"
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
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_gate13_geometry_audit.json"


def _extract_polygonal(geom: Any) -> tuple[Any, int]:
    """Extract only polygonal components from a geometry, returning (geom, dropped_non_poly_count)."""
    if geom is None or geom.is_empty:
        return Polygon(), 0
    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom, 0
    if isinstance(geom, GeometryCollection):
        polys: list[Polygon] = []
        dropped = 0
        for g in geom.geoms:
            if isinstance(g, Polygon):
                if not g.is_empty and g.area > 0:
                    polys.append(g)
                else:
                    dropped += 1
            elif isinstance(g, MultiPolygon):
                for p in g.geoms:
                    if not p.is_empty and p.area > 0:
                        polys.append(p)
                    else:
                        dropped += 1
            else:
                dropped += 1
        if not polys:
            return Polygon(), dropped
        if len(polys) == 1:
            return polys[0], dropped
        return MultiPolygon(polys), dropped
    return Polygon(), 1


def _part_count(geom: Any) -> int:
    if geom is None or geom.is_empty:
        return 0
    if isinstance(geom, Polygon):
        return 1
    if isinstance(geom, MultiPolygon):
        return len(geom.geoms)
    if isinstance(geom, GeometryCollection):
        return len(geom.geoms)
    return 1


def _controlled_repair_audit(gdf_raw: gpd.GeoDataFrame, label: str) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """Reproject to EPSG:3035 and apply controlled make_valid repair with full telemetry."""
    inv_raw_crs = int((~gdf_raw.geometry.is_valid).sum())
    g3035 = gdf_raw.to_crs("EPSG:3035").copy()

    valid_mask = g3035.geometry.is_valid
    n_invalid = int((~valid_mask).sum())

    reason_counts: Counter[str] = Counter()
    repaired_geoms = list(g3035.geometry.values)
    area_before_invalid_m2 = 0.0
    area_after_invalid_m2 = 0.0
    max_single_delta_m2 = 0.0
    total_dropped_non_poly = 0
    features_became_empty = 0
    features_part_count_changed = 0
    repaired_types: Counter[str] = Counter()

    raw_total_area_m2 = float(g3035.geometry.area.sum())

    for idx in range(len(repaired_geoms)):
        if valid_mask.iloc[idx]:
            continue
        orig = repaired_geoms[idx]
        reason = explain_validity(orig).split("[")[0].strip()
        reason_counts[reason] += 1

        orig_area = float(orig.area)
        area_before_invalid_m2 += orig_area
        orig_parts = _part_count(orig)

        fixed_raw = make_valid(orig)
        repaired_types[fixed_raw.geom_type] += 1
        fixed_poly, dropped_cnt = _extract_polygonal(fixed_raw)
        total_dropped_non_poly += dropped_cnt

        fixed_area = float(fixed_poly.area)
        area_after_invalid_m2 += fixed_area
        delta = abs(fixed_area - orig_area)
        max_single_delta_m2 = max(max_single_delta_m2, delta)

        if fixed_poly.is_empty or fixed_area == 0.0:
            features_became_empty += 1
        if _part_count(fixed_poly) != orig_parts:
            features_part_count_changed += 1

        repaired_geoms[idx] = fixed_poly

    g3035 = g3035.set_geometry(gpd.GeoSeries(repaired_geoms, index=g3035.index, crs="EPSG:3035"))
    repaired_total_area_m2 = float(g3035.geometry.area.sum())
    remaining_invalid = int((~g3035.geometry.is_valid).sum())
    net_delta_m2 = repaired_total_area_m2 - raw_total_area_m2

    report = {
        "layer": label,
        "total_features": len(g3035),
        "invalid_in_raw_crs": inv_raw_crs,
        "invalid_in_epsg3035_before_repair": n_invalid,
        "invalid_pct_of_features": round((n_invalid / max(len(g3035), 1)) * 100.0, 3),
        "invalidity_reasons_epsg3035": dict(reason_counts),
        "repair_method": "shapely.make_valid + polygonal_component_extraction",
        "make_valid_output_geom_types": dict(repaired_types),
        "dropped_non_polygonal_or_zero_area_components": total_dropped_non_poly,
        "features_with_changed_part_count": features_part_count_changed,
        "features_became_empty_after_repair": features_became_empty,
        "remaining_invalid_after_repair": remaining_invalid,
        "total_area_before_repair_km2": round(raw_total_area_m2 / 1e6, 6),
        "total_area_after_repair_km2": round(repaired_total_area_m2 / 1e6, 6),
        "net_area_delta_m2": round(net_delta_m2, 2),
        "net_area_delta_km2": round(net_delta_m2 / 1e6, 6),
        "net_area_delta_pct": round((net_delta_m2 / max(raw_total_area_m2, 1e-9)) * 100.0, 6),
        "invalid_subset_area_before_km2": round(area_before_invalid_m2 / 1e6, 6),
        "invalid_subset_area_after_km2": round(area_after_invalid_m2 / 1e6, 6),
        "max_single_feature_abs_delta_m2": round(max_single_delta_m2, 2),
    }
    return g3035, report


def _load_pilot_watersheds() -> dict[str, tuple[Any, gpd.GeoDataFrame]]:
    sub_po = gpd.read_file(ADBPO_SUBBASINS_SHP)
    sec_mask = sub_po.apply(lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1)
    sec_sub = sub_po[sec_mask].to_crs("EPSG:3035").copy()
    sec_sub["geometry"] = sec_sub.geometry.apply(lambda g: _extract_polygonal(make_valid(g))[0])
    sec_union = sec_sub.geometry.union_all()

    sir_gj = json.loads(SIR_BACINI_GEOJSON.read_text(encoding="utf-8"))
    omb_feat = next(
        f for f in sir_gj["features"] if (f["properties"].get("id_stazion") or "").strip() == "TOS01005791"
    )
    t_3003_3035 = Transformer.from_crs("EPSG:3003", "EPSG:3035", always_xy=True).transform
    omb_geom = _extract_polygonal(make_valid(transform(t_3003_3035, shape(omb_feat["geometry"]))))[0]
    omb_sub = gpd.GeoDataFrame([{"subbasin_id": "TOS01005791", "geometry": omb_geom}], crs="EPSG:3035")

    return {
        "secchia": (sec_union, sec_sub),
        "ombrone": (omb_geom, omb_sub),
    }


def _audit_istat_sections(watersheds: dict[str, tuple[Any, gpd.GeoDataFrame]]) -> dict[str, Any]:
    sec_u, _ = watersheds["secchia"]
    omb_u, _ = watersheds["ombrone"]
    pilot_bounds_32632 = (
        gpd.GeoSeries([sec_u, omb_u], crs="EPSG:3035").to_crs("EPSG:32632").total_bounds
    )
    filter_box_32632 = shapely_box(
        pilot_bounds_32632[0] - 5000,
        pilot_bounds_32632[1] - 5000,
        pilot_bounds_32632[2] + 5000,
        pilot_bounds_32632[3] + 5000,
    )

    frames: list[gpd.GeoDataFrame] = []
    region_repair_audits: dict[str, Any] = {}
    for fname in ("R03_21.zip", "R08_21.zip", "R09_21.zip"):
        zpath = RAW_VEC_DIR / "istat_2021" / fname
        with zipfile.ZipFile(zpath) as zf:
            shps = [n for n in zf.namelist() if n.lower().endswith(".shp")]
            sez_shp = next((n for n in shps if "sez" in n.lower() or "r0" in Path(n).name.lower()), shps[0])
        gdf_r = gpd.read_file(f"zip://{zpath}!{sez_shp}")
        fpoly = gpd.GeoSeries([filter_box_32632], crs="EPSG:32632").to_crs(gdf_r.crs).iloc[0]
        minx, miny, maxx, maxy = fpoly.bounds
        cand = gdf_r.cx[minx:maxx, miny:maxy].copy()
        if cand.empty:
            continue
        repaired, rep_stats = _controlled_repair_audit(cand, f"ISTAT_2021_{fname}_pilot_bbox")
        region_repair_audits[fname] = rep_stats
        repaired["SOURCE_ZIP"] = fname
        repaired["SEZ21_UID"] = repaired["SEZ21_ID"].astype(str)
        repaired["PRO_COM_6"] = repaired["PRO_COM"].astype(str).str.replace(".0", "", regex=False).str.zfill(6)
        for col in ("POP21", "FAM21", "ABI21", "EDI21"):
            repaired[col] = pd.to_numeric(repaired[col], errors="coerce") if col in repaired.columns else 0.0
        frames.append(repaired[["SOURCE_ZIP", "SEZ21_UID", "PRO_COM_6", "POP21", "FAM21", "ABI21", "EDI21", "geometry"]])

    all_sez = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs="EPSG:3035")

    basin_results: dict[str, Any] = {}
    for bkey, (b_union, b_sub) in watersheds.items():
        b_area_km2 = float(b_union.area / 1e6)
        minx, miny, maxx, maxy = b_union.bounds
        cand = all_sez.cx[minx:maxx, miny:maxy].copy()
        cand = cand[cand.geometry.intersects(b_union)].copy()
        cand["sez_total_km2"] = cand.geometry.area / 1e6

        # Duplicate checks on raw candidate sections intersecting the watershed
        dup_uid_count = int(cand["SEZ21_UID"].duplicated().sum())
        dup_wkb_count = int(cand.geometry.to_wkb().duplicated().sum())

        # Intersect sections directly with watershed polygon (for coverage, gaps, overlaps)
        clip_geoms = cand.geometry.intersection(b_union)
        clipped = cand.set_geometry(clip_geoms).copy()
        clipped = clipped[~clipped.geometry.is_empty].copy()
        clipped["clip_km2"] = clipped.geometry.area / 1e6

        sum_inter_km2 = float(clipped["clip_km2"].sum())
        union_inter = clipped.geometry.union_all()
        union_inter_km2 = float(union_inter.area / 1e6)

        gap_geom = b_union.difference(union_inter)
        gap_km2 = float(gap_geom.area / 1e6) if not gap_geom.is_empty else 0.0
        excess_over_union_km2 = sum_inter_km2 - union_inter_km2

        # Pairwise section-to-section overlap check inside watershed
        sj = gpd.sjoin(
            clipped[["SEZ21_UID", "geometry"]],
            clipped[["SEZ21_UID", "geometry"]],
            predicate="overlaps",
            how="inner",
        )
        sj_uniq = sj[sj.index < sj["index_right"]]
        pairwise_overlap_km2 = 0.0
        if not sj_uniq.empty:
            lg = clipped.geometry.loc[sj_uniq.index].values
            rg = clipped.geometry.loc[sj_uniq["index_right"].values].values
            pairwise_overlap_km2 = float(sum(a.intersection(b).area for a, b in zip(lg, rg)) / 1e6)

        # Also check subbasin-level crosswalk cells (matching the 637 / 295 split cells)
        sub_inter = gpd.overlay(cand, b_sub[["geometry"]], how="intersection")
        sub_inter["inter_km2"] = sub_inter.geometry.area / 1e6
        sig_sub = sub_inter[sub_inter["inter_km2"] >= 0.0001].copy()
        sig_sub["share_in_cell"] = sig_sub["inter_km2"] / sig_sub["sez_total_km2"].clip(lower=1e-9)

        # Watershed-level section split breakdown (avoid double counting sections split across 2 subbasins)
        sig_basin = clipped[clipped["clip_km2"] >= 0.0001].copy()
        sig_basin["share_in_basin"] = sig_basin["clip_km2"] / sig_basin["sez_total_km2"].clip(lower=1e-9)
        wholly_mask = sig_basin["share_in_basin"] >= 0.99
        split_mask = ~wholly_mask

        bins = {
            "share_0_to_10_pct": int((sig_basin["share_in_basin"] < 0.10).sum()),
            "share_10_to_50_pct": int(((sig_basin["share_in_basin"] >= 0.10) & (sig_basin["share_in_basin"] < 0.50)).sum()),
            "share_50_to_90_pct": int(((sig_basin["share_in_basin"] >= 0.50) & (sig_basin["share_in_basin"] < 0.90)).sum()),
            "share_90_to_99_pct": int(((sig_basin["share_in_basin"] >= 0.90) & (sig_basin["share_in_basin"] < 0.99)).sum()),
            "share_ge_99_pct_wholly_inside": int(wholly_mask.sum()),
        }

        boundary_sensitivity: dict[str, Any] = {}
        for var in ("POP21", "FAM21", "ABI21", "EDI21"):
            cert_in = float(sig_basin.loc[wholly_mask, var].sum())
            split_tot = float(sig_basin.loc[split_mask, var].sum())
            area_prop_split = float((sig_basin.loc[split_mask, var] * sig_basin.loc[split_mask, "share_in_basin"]).sum())
            upper = cert_in + split_tot
            boundary_sensitivity[var] = {
                "certain_wholly_inside_ge_99pct": round(cert_in, 1),
                "total_in_split_sections_full_value": round(split_tot, 1),
                "areal_proportional_on_split_diagnostic_only": round(area_prop_split, 1),
                "strict_lower_bound": round(cert_in, 1),
                "strict_upper_bound": round(upper, 1),
                "uncertainty_band_pct_of_proportional_total": round(
                    (split_tot / max(cert_in + area_prop_split, 1e-9)) * 100.0, 2
                ),
            }

        basin_results[bkey] = {
            "official_watershed_area_km2": round(b_area_km2, 6),
            "geometric_union_of_intersections_km2": round(union_inter_km2, 6),
            "sum_of_individual_intersections_km2": round(sum_inter_km2, 6),
            "uncovered_gap_area_km2": round(gap_km2, 6),
            "uncovered_gap_area_m2": round(gap_km2 * 1e6, 2),
            "uncovered_gap_pct_of_watershed": round((gap_km2 / b_area_km2) * 100.0, 6),
            "overlap_excess_sum_minus_union_km2": round(excess_over_union_km2, 6),
            "overlap_excess_sum_minus_union_m2": round(excess_over_union_km2 * 1e6, 2),
            "pairwise_overlapping_section_pairs": len(sj_uniq),
            "pairwise_section_overlap_area_km2": round(pairwise_overlap_km2, 6),
            "duplicate_SEZ21_ID_count": dup_uid_count,
            "duplicate_exact_geometry_count": dup_wkb_count,
            "unique_sections_ge_100m2_in_watershed": len(sig_basin),
            "subbasin_crosswalk_cells_ge_100m2": len(sig_sub),
            "subbasin_crosswalk_split_cells_lt_99pct": int((sig_sub["share_in_cell"] < 0.99).sum()),
            "watershed_sections_split_lt_99pct": int(split_mask.sum()),
            "watershed_section_share_distribution": bins,
            "boundary_uncertainty_diagnostic_NOT_validated_exposure": boundary_sensitivity,
        }
        print(
            f"[ISTAT Audit {bkey}] watershed={b_area_km2:.4f} km2 | union={union_inter_km2:.4f} | "
            f"sum={sum_inter_km2:.4f} | gap={gap_km2*1e6:.2f} m2 | overlap_excess={excess_over_union_km2*1e6:.2f} m2 | "
            f"dup_id={dup_uid_count} | split_sections={int(split_mask.sum())} (subbasin_split_cells={int((sig_sub['share_in_cell'] < 0.99).sum())})",
            flush=True,
        )

    return {
        "region_bbox_repair_audits": region_repair_audits,
        "basin_topological_audits": basin_results,
    }


def _audit_pai_landslides(watersheds: dict[str, tuple[Any, gpd.GeoDataFrame]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for bkey, (b_union, _) in watersheds.items():
        b_area_km2 = float(b_union.area / 1e6)
        lpath = RAW_VEC_DIR / "ispra_landslides" / f"ispra_pai_frane_2025_{bkey}.geojson"
        lgdf = gpd.read_file(lpath)
        repaired, rep_stats = _controlled_repair_audit(lgdf, f"ISPRA_PAI_2025_frane_{bkey}")

        # Intersect with watershed
        linter = repaired[repaired.geometry.intersects(b_union)].copy()
        clipped_geoms = linter.geometry.intersection(b_union)
        linter = linter.set_geometry(clipped_geoms)
        linter = linter[~linter.geometry.is_empty].copy()
        linter["area_km2"] = linter.geometry.area / 1e6

        area_by_cls = {
            str(k): round(float(g["area_km2"].sum()), 6)
            for k, g in linter.groupby("per_fr_ita")
        }
        sum_cls_km2 = float(linter["area_km2"].sum())

        # Pairwise cross-class and intra-class overlaps
        sj = gpd.sjoin(
            linter[["per_fr_ita", "geometry"]],
            linter[["per_fr_ita", "geometry"]],
            predicate="overlaps",
            how="inner",
        )
        sj_uniq = sj[sj.index < sj["index_right"]]
        cross_pairs = sj_uniq[sj_uniq["per_fr_ita_left"] != sj_uniq["per_fr_ita_right"]]
        intra_pairs = sj_uniq[sj_uniq["per_fr_ita_left"] == sj_uniq["per_fr_ita_right"]]

        cross_by_pair: dict[str, float] = {}
        cross_total_m2 = 0.0
        for row_idx, r in cross_pairs.iterrows():
            g1 = linter.geometry.loc[row_idx]
            g2 = linter.geometry.loc[r["index_right"]]
            ov_m2 = float(g1.intersection(g2).area)
            cross_total_m2 += ov_m2
            pair_lbl = " vs ".join(sorted([str(r["per_fr_ita_left"]), str(r["per_fr_ita_right"])]))
            cross_by_pair[pair_lbl] = round(cross_by_pair.get(pair_lbl, 0.0) + ov_m2, 2)

        intra_total_m2 = 0.0
        if not intra_pairs.empty:
            lg = linter.geometry.loc[intra_pairs.index].values
            rg = linter.geometry.loc[intra_pairs["index_right"].values].values
            intra_total_m2 = float(sum(a.intersection(b).area for a, b in zip(lg, rg)))

        out[bkey] = {
            "file": lpath.name,
            "controlled_repair_audit": rep_stats,
            "features_intersecting_watershed": len(linter),
            "area_by_class_km2": area_by_cls,
            "sum_of_class_areas_km2": round(sum_cls_km2, 6),
            "watershed_share_pct": round((sum_cls_km2 / b_area_km2) * 100.0, 3),
            "cross_class_overlapping_pairs": len(cross_pairs),
            "cross_class_overlap_area_m2": round(cross_total_m2, 2),
            "cross_class_overlap_area_km2": round(cross_total_m2 / 1e6, 6),
            "cross_class_overlap_by_class_pair_m2": cross_by_pair,
            "intra_class_overlapping_pairs": len(intra_pairs),
            "intra_class_overlap_area_m2": round(intra_total_m2, 2),
            "exclusivity_conclusion": (
                "No inter-class overlap detected at EPSG:3035 precision"
                if cross_total_m2 == 0.0
                else (
                    f"Substantially mutually exclusive at audit precision, NOT strictly disjoint "
                    f"(residual inter-class overlap = {cross_total_m2:.2f} m2 = {cross_total_m2/1e6:.6f} km2 "
                    f"across {len(cross_pairs)} polygon pairs; requires deterministic precedence rule before modeling)."
                )
            ),
        }
        print(
            f"[PAI Frane {bkey}] invalid={rep_stats['invalid_in_epsg3035_before_repair']}/{rep_stats['total_features']} "
            f"({rep_stats['invalid_pct_of_features']}%) | delta={rep_stats['net_area_delta_m2']:.2f} m2 | "
            f"dropped_non_poly={rep_stats['dropped_non_polygonal_or_zero_area_components']} | "
            f"cross_ov={cross_total_m2:.2f} m2 ({len(cross_pairs)} pairs) | intra_ov={intra_total_m2:.2f} m2",
            flush=True,
        )
    return out


def _pairwise_p3_p2_p1_matrix(
    u3: Any, u2: Any, u1: Any, basin_area_km2: float
) -> dict[str, Any]:
    def _a(g: Any) -> float:
        return float(g.area / 1e6) if (g is not None and not g.is_empty) else 0.0

    def _inter(a: Any, b: Any) -> Any:
        if a is None or b is None or a.is_empty or b.is_empty:
            return Polygon()
        return a.intersection(b)

    def _diff(a: Any, b: Any) -> Any:
        if a is None or a.is_empty:
            return Polygon()
        if b is None or b.is_empty:
            return a
        return a.difference(b)

    a3, a2, a1 = _a(u3), _a(u2), _a(u1)
    i32 = _inter(u3, u2)
    i31 = _inter(u3, u1)
    i21 = _inter(u2, u1)
    i321 = _inter(i32, u1)

    valid_us = [g for g in (u3, u2, u1) if g is not None and not g.is_empty]
    u_all = gpd.GeoSeries(valid_us).union_all() if valid_us else Polygon()
    a_all = _a(u_all)

    # Disjoint priority decomposition P3 > P2 > P1
    disj_p3 = a3
    disj_p2 = _a(_diff(u2, u3))
    u32 = gpd.GeoSeries([g for g in (u3, u2) if g is not None and not g.is_empty]).union_all() if (u3 or u2) else Polygon()
    disj_p1 = _a(_diff(u1, u32))

    return {
        "area_P3_km2": round(a3, 4),
        "area_P2_km2": round(a2, 4),
        "area_P1_km2": round(a1, 4),
        "naive_sum_P3_P2_P1_km2": round(a3 + a2 + a1, 4),
        "true_union_P3_U_P2_U_P1_km2": round(a_all, 4),
        "true_union_share_of_watershed_pct": round((a_all / basin_area_km2) * 100.0, 2),
        "overlap_P3_inter_P2_km2": round(_a(i32), 4),
        "overlap_P3_inter_P1_km2": round(_a(i31), 4),
        "overlap_P2_inter_P1_km2": round(_a(i21), 4),
        "overlap_P3_inter_P2_inter_P1_km2": round(_a(i321), 4),
        "pct_of_P3_inside_P2": round((_a(i32) / max(a3, 1e-9)) * 100.0, 2) if a3 > 0 else 0.0,
        "pct_of_P3_inside_P1": round((_a(i31) / max(a3, 1e-9)) * 100.0, 2) if a3 > 0 else 0.0,
        "pct_of_P2_inside_P1": round((_a(i21) / max(a2, 1e-9)) * 100.0, 2) if a2 > 0 else 0.0,
        "pct_of_P1_inside_P2": round((_a(i21) / max(a1, 1e-9)) * 100.0, 2) if a1 > 0 else 0.0,
        "pct_of_P1_inside_P3": round((_a(i31) / max(a1, 1e-9)) * 100.0, 2) if a1 > 0 else 0.0,
        "geometric_disjoint_priority_P3_gt_P2_gt_P1_km2": {
            "P3_exclusive": round(disj_p3, 4),
            "P2_minus_P3": round(disj_p2, 4),
            "P1_minus_P3_U_P2": round(disj_p1, 4),
            "sum_check_equals_union_km2": round(disj_p3 + disj_p2 + disj_p1, 4),
        },
    }


def _audit_flood_semantics(watersheds: dict[str, tuple[Any, gpd.GeoDataFrame]]) -> dict[str, Any]:
    out: dict[str, Any] = {}

    # 1. ARPAE Emilia-Romagna PGRA 2026 on Secchia
    sec_u, _ = watersheds["secchia"]
    sec_area = float(sec_u.area / 1e6)
    arpae_path = RAW_VEC_DIR / "pgra_flood" / "arpae_pgra_secchia_bbox.geojson"
    agdf = gpd.read_file(arpae_path)
    a3035, a_rep = _controlled_repair_audit(agdf, "ARPAE_PGRA_2026_secchia_bbox")
    ainter = a3035[a3035.geometry.intersects(sec_u)].copy()
    ainter = ainter.set_geometry(ainter.geometry.intersection(sec_u))
    ainter = ainter[~ainter.geometry.is_empty].copy()
    ainter["clip_km2"] = ainter.geometry.area / 1e6

    # Inspect all non-geometry attributes to understand ARPAE schema & breakdown
    non_geom_cols = [c for c in ainter.columns if c not in ("geometry", "clip_km2")]
    distinct_vals = {
        c: sorted({str(v) for v in ainter[c].dropna().unique()})[:20]
        for c in non_geom_cols
    }

    # Group breakdown by classe_pericolosita and any reticolo / scenario / tipo column
    breakdown_rows = []
    group_cols = [c for c in ("classe_pericolosita", "reticolo", "scenario", "tipo_reticolo", "ambito", "anno") if c in ainter.columns]
    if group_cols:
        for keys, grp in ainter.groupby(group_cols, dropna=False):
            key_dict = dict(zip(group_cols, keys if isinstance(keys, tuple) else (keys,)))
            key_dict["n_features"] = len(grp)
            key_dict["sum_feature_area_km2"] = round(float(grp["clip_km2"].sum()), 4)
            key_dict["union_area_km2"] = round(float(grp.geometry.union_all().area / 1e6), 4)
            breakdown_rows.append(key_dict)

    arpae_unions: dict[str, Any] = {}
    for cls in ("P3", "P2", "P1"):
        sub = ainter[ainter["classe_pericolosita"].astype(str).str.upper() == cls]
        arpae_unions[cls] = sub.geometry.union_all() if not sub.empty else Polygon()

    arpae_matrix = _pairwise_p3_p2_p1_matrix(
        arpae_unions["P3"], arpae_unions["P2"], arpae_unions["P1"], sec_area
    )
    out["arpae_pgra_2026_secchia"] = {
        "file": arpae_path.name,
        "controlled_repair_audit": a_rep,
        "features_intersecting_secchia": len(ainter),
        "attribute_columns": non_geom_cols,
        "distinct_attribute_values_in_secchia": distinct_vals,
        "breakdown_by_key_attributes": breakdown_rows,
        "pairwise_geometric_overlap_matrix": arpae_matrix,
    }
    print(
        f"[ARPAE PGRA Secchia] P3={arpae_matrix['area_P3_km2']}, P2={arpae_matrix['area_P2_km2']}, "
        f"P1={arpae_matrix['area_P1_km2']} | union={arpae_matrix['true_union_P3_U_P2_U_P1_km2']} | "
        f"P3∩P2={arpae_matrix['overlap_P3_inter_P2_km2']} ({arpae_matrix['pct_of_P3_inside_P2']}% of P3) | "
        f"P2∩P1={arpae_matrix['overlap_P2_inter_P1_km2']} ({arpae_matrix['pct_of_P2_inside_P1']}% of P2, "
        f"{arpae_matrix['pct_of_P1_inside_P2']}% of P1) | P3∩P1={arpae_matrix['overlap_P3_inter_P1_km2']}",
        flush=True,
    )

    # 2. ISPRA v4.0 on Secchia & Ombrone
    for bkey, (b_union, _) in watersheds.items():
        b_area = float(b_union.area / 1e6)
        rep_by_scen: dict[str, Any] = {}
        u_by_scen: dict[str, Any] = {}
        for scen in ("p3", "p2", "p1"):
            fpath = RAW_VEC_DIR / "pgra_flood" / f"ispra_flood_{scen}_{bkey}.geojson"
            gdf = gpd.read_file(fpath)
            g3035, rstat = _controlled_repair_audit(gdf, f"ISPRA_v4_{scen}_{bkey}")
            rep_by_scen[scen] = rstat
            clipped = g3035.geometry.intersection(b_union)
            clipped = clipped[~clipped.is_empty]
            u_by_scen[scen] = clipped.union_all() if len(clipped) else Polygon()
        mat = _pairwise_p3_p2_p1_matrix(u_by_scen["p3"], u_by_scen["p2"], u_by_scen["p1"], b_area)
        out[f"ispra_v4_{bkey}"] = {
            "controlled_repair_by_scenario": rep_by_scen,
            "pairwise_geometric_overlap_matrix": mat,
        }
        print(
            f"[ISPRA v4 {bkey}] P3={mat['area_P3_km2']}, P2={mat['area_P2_km2']}, P1={mat['area_P1_km2']} | "
            f"union={mat['true_union_P3_U_P2_U_P1_km2']} | P3_in_P2={mat['pct_of_P3_inside_P2']}% | "
            f"P2_in_P1={mat['pct_of_P2_inside_P1']}%",
            flush=True,
        )

    return out


def _check_required_raw_inputs() -> dict[str, str]:
    """Classify required raw inputs before execution to separate NOT_ACQUIRED from MISSING_DATA."""
    required = [
        ADBPO_SUBBASINS_SHP,
        SIR_BACINI_GEOJSON,
        RAW_VEC_DIR / "istat_2021" / "R03_21.zip",
        RAW_VEC_DIR / "istat_2021" / "R08_21.zip",
        RAW_VEC_DIR / "istat_2021" / "R09_21.zip",
        RAW_VEC_DIR / "ispra_landslides" / "ispra_pai_frane_2025_secchia.geojson",
        RAW_VEC_DIR / "ispra_landslides" / "ispra_pai_frane_2025_ombrone.geojson",
        RAW_VEC_DIR / "pgra_flood" / "arpae_pgra_secchia_bbox.geojson",
        RAW_VEC_DIR / "pgra_flood" / "ispra_flood_p3_secchia.geojson",
        RAW_VEC_DIR / "pgra_flood" / "ispra_flood_p2_secchia.geojson",
        RAW_VEC_DIR / "pgra_flood" / "ispra_flood_p1_secchia.geojson",
        RAW_VEC_DIR / "pgra_flood" / "ispra_flood_p3_ombrone.geojson",
        RAW_VEC_DIR / "pgra_flood" / "ispra_flood_p2_ombrone.geojson",
        RAW_VEC_DIR / "pgra_flood" / "ispra_flood_p1_ombrone.geojson",
    ]
    return {
        str(p.relative_to(REPO_ROOT)).replace("\\", "/"): (
            "ACQUIRED_AND_PRESENT" if p.is_file() else "NOT_ACQUIRED_RAW_ABSENT"
        )
        for p in required
    }


def main() -> None:
    input_status = _check_required_raw_inputs()
    absent = [k for k, v in input_status.items() if v != "ACQUIRED_AND_PRESENT"]
    if absent:
        report = {
            "execution_status": "CHECK_NOT_EXECUTABLE",
            "reason": (
                "One or more required raw datasets are NOT_ACQUIRED_RAW_ABSENT on disk "
                "(distinct from missing values inside acquired datasets)."
            ),
            "absent_raw_files": absent,
            "input_status": input_status,
        }
        OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        raise SystemExit(
            f"CHECK_NOT_EXECUTABLE: {len(absent)} raw file(s) NOT_ACQUIRED_RAW_ABSENT on disk: {absent}"
        )

    watersheds = _load_pilot_watersheds()
    report = {
        "execution_status": "EXECUTED",
        "crs": "EPSG:3035",
        "scope_note": (
            "Gate 1.3 rigorous geometric, topological, and semantic audit. "
            "No exposure valuation, statistical modeling, or risk aggregation is performed."
        ),
        "input_status": input_status,
        "istat_2021_topological_and_boundary_audit": _audit_istat_sections(watersheds),
        "ispra_pai_2025_landslides_repair_and_overlap_audit": _audit_pai_landslides(watersheds),
        "pgra_and_ispra_flood_geometric_semantics_audit": _audit_flood_semantics(watersheds),
    }
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote rigorous geometric audit to {OUTPUT_JSON}", flush=True)


if __name__ == "__main__":
    main()
