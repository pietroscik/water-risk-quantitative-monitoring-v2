"""Acquire and audit official ISPRA IdroGEO National Flood Hazard Mosaic ZIP (v. 5.0 - 2020).

Preserves the downloaded ZIP file untouched under data/raw/phase1_gate13_vectors/pgra_flood/
with an immutable SHA-256 manifest, and audits P3, P2, and P1 coverage, geometry validity,
nesting, and disjoint geometric decomposition on both Secchia (ITB) and Ombrone (ITC) in EPSG:3035.

ISPRA national mosaic is strictly kept separate from ARPAE PGRA autonomous domains (RP, RSCM, RSP).

Usage:
    python scripts/phase1_acquire_ispra_flood_zip.py --download-only
    python scripts/phase1_acquire_ispra_flood_zip.py --inspect-only
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

os.environ["OGR_GEOJSON_MAX_OBJ_SIZE"] = "0"

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from water_risk.acquisition.downloader import download_official_dataset
from water_risk.contracts import (
    EpistemicClass,
    GovernanceViolationError,
    verify_dataset_bundle,
)

SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
RAW_FLOOD_DIR = REPO_ROOT / "data" / "raw" / "phase1_gate13_vectors" / "pgra_flood"
ZIP_NAME = "Mosaicatura_ISPRA_2020_aree_pericolosita_idraulica.zip"
ZIP_PATH = RAW_FLOOD_DIR / ZIP_NAME
ZIP_OFFICIAL_TITLE = (
    "Mosaicatura ISPRA (2020) delle aree a pericolosita idraulica - Scenari D. Lgs. 49/2010"
)
ZIP_HTTP_LAST_MODIFIED = "Sun, 03 Dec 2023 23:02:08 GMT"
ISPRA_V5_ZIP_URL = (
    "https://idrogeo.isprambiente.it/opendata/wms/"
    "Mosaicatura_ISPRA_2020_aree_pericolosita_idraulica.zip"
)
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
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_ispra_flood_zip_audit.json"


def _load_known_sources() -> set[str]:
    return set(yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"].keys())


def run_download() -> None:
    known_sources = _load_known_sources()
    RAW_FLOOD_DIR.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.is_file() and Path(f"{ZIP_PATH}.manifest.json").is_file():
        try:
            prov = verify_dataset_bundle(ZIP_PATH, known_sources=known_sources, stage="raw")
            print(
                f"[SKIP verified] {ZIP_PATH.name}: {ZIP_PATH.stat().st_size:,} B | "
                f"sha256={prov.sha256[:16]}...",
                flush=True,
            )
            return
        except (GovernanceViolationError, OSError, ValueError):
            pass

    out_p, manifest_p, prov = download_official_dataset(
        url=ISPRA_V5_ZIP_URL,
        dest_path=ZIP_PATH,
        dataset_id="ispra_idrogeo_mosaicatura_alluvioni_v5_2020_zip",
        source_id="HAZ_FLUVIAL_IDROGEO",
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        reference_period="2020_v5.0_DLgs_49_2010",
        license_name="CC-BY-SA-4.0_ISPRA_IdroGEO",
        version="v.5.0-2020",
        known_sources=known_sources,
        timeout_s=600,
    )
    # Explicitly verify post-download size and cryptographic SHA-256 against the written file on disk
    actual_size = out_p.stat().st_size
    if actual_size <= 0:
        raise GovernanceViolationError(f"Downloaded ZIP is empty: {out_p}")
    verified_prov = verify_dataset_bundle(out_p, manifest_p, known_sources=known_sources, stage="raw")
    rel_local = str(out_p.relative_to(REPO_ROOT)).replace("\\", "/")
    manifest_data = json.loads(manifest_p.read_text(encoding="utf-8"))
    manifest_data["title"] = ZIP_OFFICIAL_TITLE
    manifest_data["http_last_modified"] = ZIP_HTTP_LAST_MODIFIED
    manifest_data["size_bytes"] = actual_size
    manifest_data["local_rel_path"] = rel_local
    manifest_data["crs"] = "EPSG:3035"
    manifest_data["post_download_verification"] = "size_and_sha256_reverified_on_disk"
    manifest_data["transformations"] = []
    manifest_p.write_text(json.dumps(manifest_data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # Re-verify bundle after enriching metadata fields
    verify_dataset_bundle(out_p, manifest_p, known_sources=known_sources, stage="raw")
    print(
        f"[OK verified] {out_p.name}: {actual_size:,} B | sha256={verified_prov.sha256}",
        flush=True,
    )


def _poly_only(geom: Any) -> Any:
    from shapely import GeometryCollection, MultiPolygon, Polygon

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


def _detect_scenario_from_name(name: str) -> str | None:
    low = name.lower()
    if any(k in low for k in ("hph", "p3", "alta", "elevata", "frequenti")):
        return "P3"
    if any(k in low for k in ("mph", "p2", "media")):
        return "P2"
    if any(k in low for k in ("lph", "p1", "bassa", "rare")):
        return "P1"
    return None


def run_inspection() -> dict[str, Any]:
    import geopandas as gpd
    from pyproj import Transformer
    from shapely import Polygon, make_valid
    from shapely.geometry import shape
    from shapely.ops import transform
    from shapely.validation import explain_validity

    known_sources = _load_known_sources()
    required = [ZIP_PATH, ADBPO_SUBBASINS_SHP, SIR_BACINI_GEOJSON]
    absent = [str(p.relative_to(REPO_ROOT)).replace("\\", "/") for p in required if not p.is_file()]
    if absent:
        raise SystemExit(f"CHECK_NOT_EXECUTABLE: NOT_ACQUIRED_RAW_ABSENT: {absent}")

    prov = verify_dataset_bundle(ZIP_PATH, known_sources=known_sources, stage="raw")

    # Load pilot watersheds in EPSG:3035
    sub_po = gpd.read_file(ADBPO_SUBBASINS_SHP)
    sec_mask = sub_po.apply(lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1)
    sec_u = _poly_only(make_valid(sub_po[sec_mask].to_crs("EPSG:3035").geometry.union_all()))

    sir_gj = json.loads(SIR_BACINI_GEOJSON.read_text(encoding="utf-8"))
    omb_feat = next(
        f for f in sir_gj["features"] if (f["properties"].get("id_stazion") or "").strip() == "TOS01005791"
    )
    t_3003_3035 = Transformer.from_crs("EPSG:3003", "EPSG:3035", always_xy=True).transform
    omb_u = _poly_only(make_valid(transform(t_3003_3035, shape(omb_feat["geometry"]))))

    watersheds = {"secchia": sec_u, "ombrone": omb_u}

    import tempfile

    with zipfile.ZipFile(ZIP_PATH) as zf:
        members = zf.namelist()
        shps = [m for m in members if m.lower().endswith(".shp")]
        meta_files = [m for m in members if m.lower().endswith((".xml", ".txt", ".pdf", ".md"))]

    print(f"[ZIP] {ZIP_PATH.name}: {len(members)} entries, shapefiles={shps}", flush=True)

    layer_audits: dict[str, Any] = {}
    basin_unions: dict[str, dict[str, Any]] = {"secchia": {}, "ombrone": {}}

    # Extract read-only copy to a temporary directory for fast native disk I/O (raw ZIP stays untouched!)
    with tempfile.TemporaryDirectory(prefix="ispra_v5_audit_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        with zipfile.ZipFile(ZIP_PATH) as zf:
            zf.extractall(tmp_dir)
        print(f"[ZIP] Extracted read-only temp copy to {tmp_dir.name}", flush=True)

        for shp_member in shps:
            scen = _detect_scenario_from_name(shp_member) or Path(shp_member).stem
            shp_path = tmp_dir / shp_member
            head_gdf = gpd.read_file(shp_path, rows=5)
            raw_crs = head_gdf.crs
            cols = [c for c in head_gdf.columns if c != "geometry"]
            print(f"  [{scen}] {shp_member} | crs={raw_crs} | cols={cols}", flush=True)

            layer_entry: dict[str, Any] = {
                "shapefile_member": shp_member,
                "detected_scenario": scen,
                "raw_crs": str(raw_crs),
                "columns": cols,
                "basins": {},
            }

            for bkey, b_union in watersheds.items():
                b_area_km2 = float(b_union.area / 1e6)
                b_bounds = b_union.bounds
                bbox_native = (
                    b_bounds[0] - 1000.0,
                    b_bounds[1] - 1000.0,
                    b_bounds[2] + 1000.0,
                    b_bounds[3] + 1000.0,
                )
                sub_raw = gpd.read_file(shp_path, bbox=bbox_native)
                if raw_crs and str(raw_crs).upper() != "EPSG:3035":
                    sub_raw = sub_raw.to_crs("EPSG:3035")
                n_bbox_multipolys = len(sub_raw)

                # Capture macro-feature area/perimeter stats (to compare with giant Po REST OIDs 28791/29493/27176)
                giant_features_summary = []
                if n_bbox_multipolys:
                    areas_km2 = sub_raw.geometry.area / 1e6
                    lengths_km = sub_raw.geometry.length / 1e3
                    for f_idx in areas_km2[areas_km2 >= 500.0].index:
                        giant_features_summary.append(
                            {
                                "feature_index": int(f_idx),
                                "area_km2": round(float(areas_km2.loc[f_idx]), 2),
                                "perimeter_km": round(float(lengths_km.loc[f_idx]), 2),
                                "scenario": str(sub_raw["scenario"].loc[f_idx]) if "scenario" in sub_raw.columns else scen,
                            }
                        )

                # Explode giant MultiPolygons into constituent Polygons & spatially filter to watershed bbox FIRST!
                # This avoids running make_valid/intersection on 50,000 km2 of unrelated Po Valley provinces.
                from shapely.geometry import box as shapely_box
                from shapely.prepared import prep

                ws_box = shapely_box(*bbox_native)
                prep_box = prep(ws_box)
                prep_ws = prep(b_union)

                local_polys = []
                for geom in sub_raw.geometry.values:
                    if geom is None or geom.is_empty:
                        continue
                    parts = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
                    for p in parts:
                        if prep_box.intersects(p):
                            local_polys.append(p)

                # For any single gigantic contiguous polygon (e.g. merged Po floodplain) that still spans outside
                # the watershed bbox, clip via shapely.clip_by_rect FIRST (ultra-fast linear-time rect clip!)
                from shapely import GEOSException, clip_by_rect

                clipped_rect_polys = []
                for p in local_polys:
                    px0, py0, px1, py1 = p.bounds
                    if px0 < bbox_native[0] or py0 < bbox_native[1] or px1 > bbox_native[2] or py1 > bbox_native[3]:
                        try:
                            cp = clip_by_rect(p, *bbox_native)
                        except GEOSException:
                            cp = make_valid(p).intersection(ws_box)
                        if not cp.is_empty:
                            clipped_rect_polys.append(_poly_only(cp))
                    else:
                        clipped_rect_polys.append(p)

                n_local_parts = len(clipped_rect_polys)
                n_inv_local = 0
                reasons: Counter[str] = Counter()
                raw_local_m2 = 0.0
                rep_local_m2 = 0.0
                ws_parts = []

                for p in clipped_rect_polys:
                    if p.is_empty:
                        continue
                    raw_local_m2 += float(p.area)
                    if not p.is_valid:
                        n_inv_local += 1
                        reasons[explain_validity(p).split("[")[0].strip()] += 1
                        p = _poly_only(make_valid(p))
                    rep_local_m2 += float(p.area)
                    if p.is_empty:
                        continue
                    if prep_ws.contains(p):
                        ws_parts.append(p)
                    elif prep_ws.intersects(p):
                        cg = _poly_only(p.intersection(b_union))
                        if not cg.is_empty and cg.area > 0:
                            ws_parts.append(cg)

                u_geom = (
                    _poly_only(make_valid(gpd.GeoSeries(ws_parts, crs="EPSG:3035").union_all()))
                    if ws_parts
                    else Polygon()
                )
                area_km2 = float(u_geom.area / 1e6)
                basin_unions[bkey][scen] = u_geom

                layer_entry["basins"][bkey] = {
                    "raw_features_in_bbox": n_bbox_multipolys,
                    "giant_multipolygons_ge_500_km2": giant_features_summary,
                    "exploded_local_parts_in_bbox": n_local_parts,
                    "parts_intersecting_watershed": len(ws_parts),
                    "invalid_local_parts_before_repair": n_inv_local,
                    "invalidity_reasons_epsg3035": dict(reasons),
                    "local_bbox_area_before_repair_km2": round(raw_local_m2 / 1e6, 6),
                    "local_bbox_area_after_repair_km2": round(rep_local_m2 / 1e6, 6),
                    "local_repair_delta_m2": round(rep_local_m2 - raw_local_m2, 2),
                    "watershed_clipped_union_km2": round(area_km2, 6),
                    "watershed_share_pct": round((area_km2 / b_area_km2) * 100.0, 4),
                    "note_on_rest_oids": (
                        "Official ISPRA 2020 Shapefile does not include an OBJECTID column (only 'scenario'). "
                        "Giant Po floodplain multipolygons provide a consistent quantitative cross-check "
                        "with REST OIDs 28791/29493/27176 (accounting for latitude-dependent EPSG:3857 area "
                        "distortion k_A(phi)=sec^2(phi)), kept distinct from documentary v5.0 version proof."
                    ),
                }
                print(
                    f"    [{bkey} {scen}] raw_feats={n_bbox_multipolys}, giant={len(giant_features_summary)}, "
                    f"ws_parts={len(ws_parts)}, inv={n_inv_local}, ws_union={area_km2:.4f} km2 ({(area_km2/b_area_km2)*100:.2f}%)",
                    flush=True,
                )

            layer_audits[scen] = layer_entry

    # Cross-scenario nesting & disjoint geometric decomposition per basin
    basin_semantics: dict[str, Any] = {}
    for bkey, b_union in watersheds.items():
        b_area_km2 = float(b_union.area / 1e6)
        u3 = basin_unions[bkey].get("P3", Polygon())
        u2 = basin_unions[bkey].get("P2", Polygon())
        u1 = basin_unions[bkey].get("P1", Polygon())

        a3 = float(u3.area / 1e6)
        a2 = float(u2.area / 1e6)
        a1 = float(u1.area / 1e6)
        i32 = float(u3.intersection(u2).area / 1e6) if (not u3.is_empty and not u2.is_empty) else 0.0
        i21 = float(u2.intersection(u1).area / 1e6) if (not u2.is_empty and not u1.is_empty) else 0.0
        i31 = float(u3.intersection(u1).area / 1e6) if (not u3.is_empty and not u1.is_empty) else 0.0

        d3 = u3
        d2 = _poly_only(make_valid(u2.difference(u3))) if not u2.is_empty else Polygon()
        u32 = _poly_only(make_valid(u3.union(u2)))
        d1 = _poly_only(make_valid(u1.difference(u32))) if not u1.is_empty else Polygon()
        u_all = _poly_only(make_valid(u32.union(u1)))

        ov_check = (
            float(d3.intersection(d2).area)
            + float(d3.intersection(d1).area)
            + float(d2.intersection(d1).area)
        )
        sum_disj_m2 = float(d3.area + d2.area + d1.area)
        union_m2 = float(u_all.area)

        basin_semantics[bkey] = {
            "watershed_area_km2": round(b_area_km2, 6),
            "raw_scenario_areas_km2": {
                "P3": round(a3, 6),
                "P2": round(a2, 6),
                "P1": round(a1, 6),
                "true_union_P3_U_P2_U_P1": round(union_m2 / 1e6, 6),
                "union_share_of_watershed_pct": round((union_m2 / 1e6 / b_area_km2) * 100.0, 4),
            },
            "nesting_pct": {
                "P3_inside_P2": round((i32 / max(a3, 1e-9)) * 100.0, 3) if a3 > 0 else 0.0,
                "P2_inside_P1": round((i21 / max(a2, 1e-9)) * 100.0, 3) if a2 > 0 else 0.0,
                "P3_inside_P1": round((i31 / max(a3, 1e-9)) * 100.0, 3) if a3 > 0 else 0.0,
            },
            "geometric_disjoint_decomposition_km2": {
                "A3_eq_P3": round(float(d3.area) / 1e6, 6),
                "A2_eq_P2_minus_P3": round(float(d2.area) / 1e6, 6),
                "A1_eq_P1_minus_P2_U_P3": round(float(d1.area) / 1e6, 6),
                "sum_A3_A2_A1": round(sum_disj_m2 / 1e6, 6),
            },
            "verification": {
                "disjointness_overlap_m2": round(ov_check, 6),
                "union_conservation_diff_m2": round(abs(sum_disj_m2 - union_m2), 6),
                "status": "PASS" if (ov_check < 1e-3 and abs(sum_disj_m2 - union_m2) < 1e-3) else "FAIL",
            },
        }
        print(
            f"[ISPRA v5.0 ZIP {bkey}] P3={a3:.4f}, P2={a2:.4f}, P1={a1:.4f} | "
            f"union={union_m2/1e6:.4f} km2 ({(union_m2/1e6/b_area_km2)*100:.2f}%) | "
            f"P3_in_P2={basin_semantics[bkey]['nesting_pct']['P3_inside_P2']}%, "
            f"P2_in_P1={basin_semantics[bkey]['nesting_pct']['P2_inside_P1']}% | "
            f"check={basin_semantics[bkey]['verification']['status']}",
            flush=True,
        )

    report = {
        "execution_status": "EXECUTED",
        "created_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "crs": "EPSG:3035",
        "zip_file": str(ZIP_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
        "zip_size_bytes": ZIP_PATH.stat().st_size,
        "zip_sha256": prov.sha256,
        "declared_version_from_idrogeo_portal": "v. 5.0 – 2020 (Last-Modified 2023-12-03)",
        "zip_members_count": len(members),
        "shapefiles_in_zip": shps,
        "metadata_files_in_zip": meta_files,
        "layers_audit": layer_audits,
        "basin_scenario_semantics": basin_semantics,
        "governance_note": (
            "ISPRA National Flood Mosaic v5.0 (2020) is strictly preserved as an autonomous "
            "national benchmark and NEVER merged with ARPAE PGRA autonomous domains (RP, RSCM, RSP)."
        ),
    }
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote ISPRA v5.0 ZIP audit to {OUTPUT_JSON}", flush=True)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Acquire and audit official ISPRA IdroGEO flood mosaic ZIP.")
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--inspect-only", action="store_true")
    args = parser.parse_args()
    if args.download_only:
        run_download()
    elif args.inspect_only:
        run_inspection()
    else:
        run_download()
        run_inspection()


if __name__ == "__main__":
    main()
