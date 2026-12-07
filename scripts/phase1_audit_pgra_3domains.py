"""Audit and decompose PGRA Secchia hydraulic flood hazard across three autonomous domains.

Implements the approved three-domain architecture without conflating RP, RSCM, and RSP:
- RP (Reticolo Principale): cumulative P3, P2, P1 -> geometric decomposition A3=P3, A2=P2\\P3, A1=P1\\(P2 U P3).
- RSCM (Reticolo Secondario Collinare-Montano): cumulative P3, P2, P1 -> geometric decomposition A3, A2, A1.
- Cross-domain overlap & continuity audit between RP and RSCM (kept separate prior to any aggregation).
- RSP (Reticolo Secondario di Pianura): autonomous domain with P3 and P2 only;
  * P1 is explicitly recorded as MISSING_NOT_MAPPED_IN_SOURCE (NEVER zero, NEVER reconstructed);
  * tritorno == -777 is explicitly recorded as SPECIAL_NON_NUMERIC_SENTINEL.

Also documents the incomplete ISPRA v4.0 Secchia REST coverage without silently substituting it.

Usage:
    python scripts/phase1_audit_pgra_3domains.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

os.environ["OGR_GEOJSON_MAX_OBJ_SIZE"] = "0"

import geopandas as gpd
from shapely import GeometryCollection, MultiPolygon, Polygon, make_valid

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from water_risk.contracts import (
    DataOrigin,
    DatasetProvenance,
    EpistemicClass,
    compute_file_sha256,
)

RAW_FLOOD_DIR = REPO_ROOT / "data" / "raw" / "phase1_gate13_vectors" / "pgra_flood"
ADBPO_SUBBASINS_SHP = (
    REPO_ROOT
    / "data"
    / "raw"
    / "phase1_geometries"
    / "adbpo"
    / "AdbPo_sottobac_12nov13_UTMED50.SHP"
)
DERIVED_DIR = REPO_ROOT / "data" / "processed" / "phase1_gate13_derived"
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_pgra_secchia_3domains_audit.json"

RULE_ID = "PGRA_GEOMETRIC_DECOMPOSITION_V1"


def _poly_only(geom: Any) -> Any:
    if geom is None or geom.is_empty:
        return Polygon()
    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom
    if isinstance(geom, GeometryCollection):
        polys = []
        for g in geom.geoms:
            if isinstance(g, Polygon) and g.area > 0:
                polys.append(g)
            elif isinstance(g, MultiPolygon):
                polys.extend(p for p in g.geoms if p.area > 0)
        if not polys:
            return Polygon()
        return polys[0] if len(polys) == 1 else MultiPolygon(polys)
    return Polygon()


def _union_class(gdf: gpd.GeoDataFrame, cls_label: str) -> Any:
    sub = gdf[gdf["classe_pericolosita"].astype(str).str.upper() == cls_label]
    if sub.empty:
        return Polygon()
    return _poly_only(make_valid(sub.geometry.union_all()))


def _decompose_cumulative_domain(
    gdf_domain: gpd.GeoDataFrame, domain_code: str, basin_area_km2: float
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    p3 = _union_class(gdf_domain, "P3")
    p2 = _union_class(gdf_domain, "P2")
    p1 = _union_class(gdf_domain, "P1")

    a3_g = p3
    a2_g = _poly_only(make_valid(p2.difference(p3))) if not p2.is_empty else Polygon()
    u32 = _poly_only(make_valid(p3.union(p2)))
    a1_g = _poly_only(make_valid(p1.difference(u32))) if not p1.is_empty else Polygon()
    u_all = _poly_only(make_valid(u32.union(p1)))

    # Strict disjointness checks
    ov_32 = float(a3_g.intersection(a2_g).area) if (not a3_g.is_empty and not a2_g.is_empty) else 0.0
    ov_31 = float(a3_g.intersection(a1_g).area) if (not a3_g.is_empty and not a1_g.is_empty) else 0.0
    ov_21 = float(a2_g.intersection(a1_g).area) if (not a2_g.is_empty and not a1_g.is_empty) else 0.0
    sum_disjoint_m2 = float(a3_g.area + a2_g.area + a1_g.area)
    union_m2 = float(u_all.area)
    conservation_diff_m2 = abs(sum_disjoint_m2 - union_m2)

    # Nesting diagnostics on raw cumulative classes
    p3_in_p2_pct = (
        round((float(p3.intersection(p2).area) / max(float(p3.area), 1e-9)) * 100.0, 3)
        if not p3.is_empty
        else 0.0
    )
    p2_in_p1_pct = (
        round((float(p2.intersection(p1).area) / max(float(p2.area), 1e-9)) * 100.0, 3)
        if not p2.is_empty
        else 0.0
    )

    tritorno_by_cls = {
        cls: sorted({str(v) for v in gdf_domain[gdf_domain["classe_pericolosita"] == cls]["tritorno"].dropna().unique()})
        for cls in ("P3", "P2", "P1")
    }

    summary = {
        "domain": domain_code,
        "scenario_completeness": "COMPLETE_P3_P2_P1",
        "feature_count_intersecting_secchia": len(gdf_domain),
        "tritorno_values_by_class": tritorno_by_cls,
        "raw_cumulative_areas_km2": {
            "P3": round(float(p3.area) / 1e6, 6),
            "P2": round(float(p2.area) / 1e6, 6),
            "P1": round(float(p1.area) / 1e6, 6),
            "true_union_P3_U_P2_U_P1": round(union_m2 / 1e6, 6),
            "union_share_of_watershed_pct": round((union_m2 / 1e6 / basin_area_km2) * 100.0, 4),
        },
        "nesting_verification_pct": {
            "P3_inside_P2": p3_in_p2_pct,
            "P2_inside_P1": p2_in_p1_pct,
        },
        "geometric_disjoint_decomposition_km2": {
            "A3_eq_P3": round(float(a3_g.area) / 1e6, 6),
            "A2_eq_P2_minus_P3": round(float(a2_g.area) / 1e6, 6),
            "A1_eq_P1_minus_P2_U_P3": round(float(a1_g.area) / 1e6, 6),
            "sum_A3_A2_A1": round(sum_disjoint_m2 / 1e6, 6),
        },
        "verification": {
            "pairwise_disjointness_overlap_m2": round(ov_32 + ov_31 + ov_21, 6),
            "union_conservation_diff_m2": round(conservation_diff_m2, 6),
            "status": "PASS" if (ov_32 + ov_31 + ov_21 < 1e-3 and conservation_diff_m2 < 1e-3) else "FAIL",
        },
        "_union_geom": u_all,
        "_class_geoms": {"P3": p3, "P2": p2, "P1": p1},
    }

    rows = []
    for band, g in (("A3_P3", a3_g), ("A2_P2_minus_P3", a2_g), ("A1_P1_minus_P2_U_P3", a1_g)):
        if not g.is_empty and g.area > 0:
            rows.append(
                {
                    "domain": domain_code,
                    "band": band,
                    "rule_id": RULE_ID,
                    "area_km2": round(float(g.area) / 1e6, 6),
                    "geometry": g,
                }
            )
    return summary, rows


def main() -> None:
    arpae_path = RAW_FLOOD_DIR / "arpae_pgra_secchia_bbox.geojson"
    required = [ADBPO_SUBBASINS_SHP, arpae_path]
    absent = [str(p.relative_to(REPO_ROOT)).replace("\\", "/") for p in required if not p.is_file()]
    if absent:
        raise SystemExit(f"CHECK_NOT_EXECUTABLE: missing raw files on disk: {absent}")

    sub_po = gpd.read_file(ADBPO_SUBBASINS_SHP)
    sec_mask = sub_po.apply(lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1)
    sec_u = _poly_only(make_valid(sub_po[sec_mask].to_crs("EPSG:3035").geometry.union_all()))
    sec_area_km2 = float(sec_u.area / 1e6)

    agdf = gpd.read_file(arpae_path).to_crs("EPSG:3035")
    agdf["geometry"] = agdf.geometry.apply(lambda g: _poly_only(make_valid(g)))
    ainter = agdf[agdf.geometry.intersects(sec_u)].copy()
    ainter = ainter.set_geometry(ainter.geometry.intersection(sec_u))
    ainter["geometry"] = ainter.geometry.apply(lambda g: _poly_only(make_valid(g)))
    ainter = ainter[~ainter.geometry.is_empty].copy()

    # 1. Domain RP (Reticolo Principale)
    rp_df = ainter[ainter["ambitoter"] == "RP"].copy()
    rp_summary, rp_rows = _decompose_cumulative_domain(rp_df, "RP", sec_area_km2)

    # 2. Domain RSCM (Reticolo Secondario Collinare-Montano)
    rscm_df = ainter[ainter["ambitoter"] == "RSCM"].copy()
    rscm_summary, rscm_rows = _decompose_cumulative_domain(rscm_df, "RSCM", sec_area_km2)

    # 3. Cross-domain RP vs RSCM overlap & continuity audit (without automatically merging!)
    u_rp = rp_summary.pop("_union_geom")
    u_rscm = rscm_summary.pop("_union_geom")
    rp_c = rp_summary.pop("_class_geoms")
    rscm_c = rscm_summary.pop("_class_geoms")

    rp_inter_rscm_total = float(u_rp.intersection(u_rscm).area)
    rp_touches_rscm = bool(u_rp.touches(u_rscm) or rp_inter_rscm_total > 0)
    rp_union_rscm_m2 = float(_poly_only(make_valid(u_rp.union(u_rscm))).area)
    cross_by_scen = {
        cls: round(float(rp_c[cls].intersection(rscm_c[cls]).area) / 1e6, 6)
        for cls in ("P3", "P2", "P1")
    }
    rp_rscm_cross = {
        "rp_total_union_km2": round(float(u_rp.area) / 1e6, 6),
        "rscm_total_union_km2": round(float(u_rscm.area) / 1e6, 6),
        "rp_inter_rscm_total_km2": round(rp_inter_rscm_total / 1e6, 6),
        "rp_inter_rscm_total_m2": round(rp_inter_rscm_total, 2),
        "rp_inter_rscm_by_scenario_km2": cross_by_scen,
        "rp_union_rscm_km2": round(rp_union_rscm_m2 / 1e6, 6),
        "territorial_contact_or_overlap": rp_touches_rscm,
        "governance_decision": (
            "RP and RSCM are preserved as autonomous domains. Any future combined RP+RSCM "
            "layer must use geometric union/difference per scenario to avoid double-counting "
            f"the {rp_inter_rscm_total/1e6:.4f} km2 overlap zone."
        ),
    }

    # 4. Domain RSP (Reticolo Secondario di Pianura — incomplete hierarchy: P1 absent, tritorno=-777)
    rsp_df = ainter[ainter["ambitoter"] == "RSP"].copy()
    rsp_p3 = _union_class(rsp_df, "P3")
    rsp_p2 = _union_class(rsp_df, "P2")
    rsp_p1 = _union_class(rsp_df, "P1")  # Must remain absent/empty
    rsp_a3 = rsp_p3
    rsp_a2 = _poly_only(make_valid(rsp_p2.difference(rsp_p3)))
    rsp_u32 = _poly_only(make_valid(rsp_p3.union(rsp_p2)))
    rsp_ov_32 = float(rsp_a3.intersection(rsp_a2).area)
    rsp_cons_diff = abs((float(rsp_a3.area) + float(rsp_a2.area)) - float(rsp_u32.area))

    tritorno_raw_vals = sorted({str(v) for v in rsp_df["tritorno"].dropna().unique()})
    rsp_inter_rp_km2 = round(float(rsp_u32.intersection(u_rp).area) / 1e6, 6)
    rsp_inter_rscm_km2 = round(float(rsp_u32.intersection(u_rscm).area) / 1e6, 6)

    rsp_summary = {
        "domain": "RSP",
        "scenario_completeness": "INCOMPLETE_P1_MISSING_NOT_MAPPED_IN_SOURCE",
        "feature_count_intersecting_secchia": len(rsp_df),
        "tritorno_raw_values": tritorno_raw_vals,
        "tritorno_handling": (
            "SPECIAL_NON_NUMERIC_SENTINEL (-777): MUST NOT be interpreted as a numeric return period."
        ),
        "P1_status": "MISSING_NOT_MAPPED_IN_SOURCE (NOT zero flood hazard; NOT artificially reconstructed)",
        "P1_features_count": int((rsp_df["classe_pericolosita"].astype(str).str.upper() == "P1").sum()),
        "P1_geometry_present": not rsp_p1.is_empty,
        "raw_areas_km2": {
            "P3": round(float(rsp_p3.area) / 1e6, 6),
            "P2": round(float(rsp_p2.area) / 1e6, 6),
            "P1": None,
            "union_P3_U_P2": round(float(rsp_u32.area) / 1e6, 6),
            "union_P3_U_P2_share_of_watershed_pct": round((float(rsp_u32.area) / 1e6 / sec_area_km2) * 100.0, 4),
        },
        "nesting_P3_inside_P2_pct": round(
            (float(rsp_p3.intersection(rsp_p2).area) / max(float(rsp_p3.area), 1e-9)) * 100.0, 3
        ),
        "geometric_disjoint_P3_P2_km2": {
            "A3_eq_P3": round(float(rsp_a3.area) / 1e6, 6),
            "A2_eq_P2_minus_P3": round(float(rsp_a2.area) / 1e6, 6),
            "A1": None,
        },
        "cross_domain_overlap_km2": {
            "RSP_P3U2_inter_RP_all": rsp_inter_rp_km2,
            "RSP_P3U2_inter_RSCM_all": rsp_inter_rscm_km2,
        },
        "verification": {
            "pairwise_disjointness_A3_A2_overlap_m2": round(rsp_ov_32, 6),
            "union_conservation_diff_m2": round(rsp_cons_diff, 6),
            "status": "PASS_INCOMPLETE_COVERAGE_DOCUMENTED" if (rsp_ov_32 < 1e-3 and rsp_cons_diff < 1e-3) else "FAIL",
        },
    }

    rsp_rows = [
        {"domain": "RSP", "band": "A3_P3", "rule_id": RULE_ID, "area_km2": round(float(rsp_a3.area) / 1e6, 6), "geometry": rsp_a3},
        {"domain": "RSP", "band": "A2_P2_minus_P3", "rule_id": RULE_ID, "area_km2": round(float(rsp_a2.area) / 1e6, 6), "geometry": rsp_a2},
    ]

    # Save three separate layers in derived GeoPackage + mandatory SHA-256 manifest (raw remains untouched)
    DERIVED_DIR.mkdir(parents=True, exist_ok=True)
    gpkg_path = DERIVED_DIR / "pgra_secchia_3domains_v1.gpkg"
    if gpkg_path.exists():
        gpkg_path.unlink()
    gpd.GeoDataFrame(rp_rows, crs="EPSG:3035").to_file(gpkg_path, layer="rp_exclusive_p3_p2_p1", driver="GPKG")
    gpd.GeoDataFrame(rscm_rows, crs="EPSG:3035").to_file(gpkg_path, layer="rscm_exclusive_p3_p2_p1", driver="GPKG")
    gpd.GeoDataFrame(rsp_rows, crs="EPSG:3035").to_file(gpkg_path, layer="rsp_exclusive_p3_p2_no_p1", driver="GPKG")

    arpae_manifest = json.loads(Path(f"{arpae_path}.manifest.json").read_text(encoding="utf-8"))
    prov = DatasetProvenance(
        dataset_id="pgra_secchia_3domains_derived_v1",
        source_id="HAZ_FLUVIAL_ABD",
        data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        url=arpae_manifest["url"],
        acquired_at_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        reference_period="2026_derived_from_arpae_pgra",
        license=arpae_manifest["license"],
        sha256=compute_file_sha256(gpkg_path),
        version="PGRA_3DOMAINS_V1",
        transformations=(
            f"derived_file={str(gpkg_path.relative_to(REPO_ROOT)).replace(chr(92), '/')}",
            f"size_bytes={gpkg_path.stat().st_size}",
            "crs=EPSG:3035",
            f"source_raw_file={str(arpae_path.relative_to(REPO_ROOT)).replace(chr(92), '/')}",
            f"source_raw_sha256={arpae_manifest['sha256']}",
            f"rule={RULE_ID}",
            "domains_kept_autonomous=RP,RSCM,RSP",
            "RP_and_RSCM=geometric_disjoint_A3_A2_A1",
            "RSP=P3_and_P2_only_P1_MISSING_NOT_MAPPED_tritorno_-777_sentinel",
        ),
    )
    Path(f"{gpkg_path}.manifest.json").write_text(prov.to_json(), encoding="utf-8")

    # Document ISPRA v4.0 Secchia gap explicitly (no silent substitution)
    ispra_gap_info: dict[str, Any] = {}
    for scen in ("p3", "p2", "p1"):
        p = RAW_FLOOD_DIR / f"ispra_flood_{scen}_secchia.geojson"
        if p.is_file():
            raw_j = json.loads(p.read_text(encoding="utf-8"))
            ispra_gap_info[scen] = {
                "expected_object_ids": raw_j.get("expected_object_ids_count"),
                "downloaded_features": len(raw_j.get("features", [])),
                "failed_object_ids": raw_j.get("failed_object_ids", []),
                "missing_count": int(raw_j.get("expected_object_ids_count", 0)) - len(raw_j.get("features", [])),
            }

    report = {
        "execution_status": "EXECUTED",
        "created_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "crs": "EPSG:3035",
        "secchia_official_watershed_km2": round(sec_area_km2, 6),
        "rule_id": RULE_ID,
        "derived_gpkg_path": str(gpkg_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "domains": {
            "RP": rp_summary,
            "RSCM": rscm_summary,
            "RSP": rsp_summary,
        },
        "cross_domain_rp_vs_rscm_audit": rp_rscm_cross,
        "ispra_v4_secchia_coverage_gap_explicit": {
            "status": "INCOMPLETE_REST_API_GAP_NOT_SILENTLY_SUBSTITUTED",
            "details_by_scenario": ispra_gap_info,
        },
    }
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[PGRA RP]   A3={rp_summary['geometric_disjoint_decomposition_km2']['A3_eq_P3']:.4f}, "
        f"A2={rp_summary['geometric_disjoint_decomposition_km2']['A2_eq_P2_minus_P3']:.4f}, "
        f"A1={rp_summary['geometric_disjoint_decomposition_km2']['A1_eq_P1_minus_P2_U_P3']:.4f} | "
        f"union={rp_summary['raw_cumulative_areas_km2']['true_union_P3_U_P2_U_P1']:.4f} km2 | "
        f"check={rp_summary['verification']['status']}",
        flush=True,
    )
    print(
        f"[PGRA RSCM] A3={rscm_summary['geometric_disjoint_decomposition_km2']['A3_eq_P3']:.4f}, "
        f"A2={rscm_summary['geometric_disjoint_decomposition_km2']['A2_eq_P2_minus_P3']:.4f}, "
        f"A1={rscm_summary['geometric_disjoint_decomposition_km2']['A1_eq_P1_minus_P2_U_P3']:.4f} | "
        f"union={rscm_summary['raw_cumulative_areas_km2']['true_union_P3_U_P2_U_P1']:.4f} km2 | "
        f"check={rscm_summary['verification']['status']}",
        flush=True,
    )
    print(
        f"[RP vs RSCM] overlap_total={rp_inter_rscm_total/1e6:.6f} km2 ({rp_inter_rscm_total:.2f} m2) | "
        f"by_scen={cross_by_scen}",
        flush=True,
    )
    print(
        f"[PGRA RSP]  A3={rsp_summary['geometric_disjoint_P3_P2_km2']['A3_eq_P3']:.4f}, "
        f"A2={rsp_summary['geometric_disjoint_P3_P2_km2']['A2_eq_P2_minus_P3']:.4f}, "
        f"A1=MISSING_NOT_MAPPED | tritorno={tritorno_raw_vals} | "
        f"overlap_RP={rsp_inter_rp_km2:.4f} km2 | overlap_RSCM={rsp_inter_rscm_km2:.4f} km2",
        flush=True,
    )
    print(f"\nWrote PGRA 3-domain audit to {OUTPUT_JSON}", flush=True)


if __name__ == "__main__":
    main()
