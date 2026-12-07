"""Gate 1.3 vectorial acquisition and geospatial preparation (NO exposure estimation or risk modeling).

Acquires and audits:
1. ISTAT 2021 Basi Territoriali (census sections + demographic attributes): R03, R08, R09.
2. PGRA / ISPRA official hydraulic flood hazard vectors (P3, P2, P1):
   - ARPAE Emilia-Romagna PGRA (2026) for Secchia (ITB)
   - ISPRA National Mosaicatura v4.0 (D.Lgs. 49/2010) P3/P2/P1 for both Secchia (ITB) and Ombrone (ITC)
3. ISPRA IdroGEO PAI 2025 landslide hazard vectors (P4/P3/P2/P1/AA), strictly separated from floods.
4. Structural crosswalk preparation: LAU (ISTAT 2025) x subbasin x census section (ISTAT 2021) in EPSG:3035.

Usage:
    python scripts/phase1_acquire_gate13_vectors.py --download-only
    python scripts/phase1_acquire_gate13_vectors.py --inspect-only
"""

from __future__ import annotations

import argparse
import json
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from water_risk.acquisition.downloader import (
    DEFAULT_USER_AGENT,
    download_official_dataset,
    register_raw_file_with_manifest,
)
from water_risk.contracts import (
    EpistemicClass,
    GovernanceViolationError,
    verify_dataset_bundle,
)

SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
RAW_VEC_DIR = REPO_ROOT / "data" / "raw" / "phase1_gate13_vectors"
ISTAT_2025_ZIP = (
    REPO_ROOT / "data" / "raw" / "phase1_geometries" / "istat" / "Limiti01012025_g.zip"
)
ADBPO_BASINS_SHP = (
    REPO_ROOT
    / "data"
    / "raw"
    / "phase1_geometries"
    / "adbpo"
    / "AdbPo_bacini_12nov13_UTMED50.SHP"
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
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_gate13_vectors_inspection.json"

ISTAT_2021_ZIPS = [
    ("R03_21.zip", "istat_basi_territoriali_2021_R03_lombardia", "https://www.istat.it/storage/cartografia/basi_territoriali/2021/R03_21.zip"),
    ("R08_21.zip", "istat_basi_territoriali_2021_R08_emilia_romagna", "https://www.istat.it/storage/cartografia/basi_territoriali/2021/R08_21.zip"),
    ("R09_21.zip", "istat_basi_territoriali_2021_R09_toscana", "https://www.istat.it/storage/cartografia/basi_territoriali/2021/R09_21.zip"),
]

ARPAE_PGRA_SECCHIA_URL = (
    "https://dati.arpae.it/api/explore/v2.1/catalog/datasets/"
    "meteo-pericolosita-idraulica-direttiva-alluvioni/exports/geojson?"
    "where=in_bbox(geo_shape,44.2,10.2,45.0,11.1)"
)

ISPRA_FLOOD_BASE = (
    "https://sinacloud.isprambiente.it/arcgisina/rest/services/"
    "Alluvioni/Aree_pericolosita_idraulica_/MapServer"
)
ISPRA_LANDSLIDE_URL = (
    "https://sinacloud.isprambiente.it/arcgisina/rest/services/"
    "PAI_Frane/Aree_pericolosita_frana_PAI/MapServer/0"
)

BASIN_BBOXES = {
    "secchia": "10.20,44.18,11.08,44.98",
    "ombrone": "11.00,42.78,11.82,43.52",
}


def _load_known_sources() -> set[str]:
    cfg = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))
    return set(cfg["sources"].keys())


def _arcgis_fetch_paginated_geojson(
    layer_url: str,
    *,
    geometry_json: dict[str, Any] | str,
    geometry_type: str,
    out_fields: str,
    batch_size: int = 40,
    timeout_s: int = 120,
) -> dict[str, Any]:
    """Fetch complete GeoJSON FeatureCollection from an ArcGIS MapServer layer via objectId batching."""
    ctx = ssl.create_default_context()
    geom_str = geometry_json if isinstance(geometry_json, str) else json.dumps(geometry_json)

    # 1. Request exact list of matching objectIds via POST (handles complex polygon filters cleanly)
    id_params = urllib.parse.urlencode(
        {
            "geometry": geom_str,
            "geometryType": geometry_type,
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "returnIdsOnly": "true",
            "f": "json",
        }
    ).encode("utf-8")
    req_ids = urllib.request.Request(
        f"{layer_url}/query",
        data=id_params,
        headers={"User-Agent": DEFAULT_USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(req_ids, timeout=timeout_s, context=ctx) as resp:
        id_payload = json.loads(resp.read().decode("utf-8"))
    oids = sorted(id_payload.get("objectIds") or [])

    all_features: list[dict[str, Any]] = []
    failed_oids: list[int] = []

    def _fetch_chunk(chunk_oids: list[int]) -> None:
        q_params = urllib.parse.urlencode(
            {
                "objectIds": ",".join(str(x) for x in chunk_oids),
                "outFields": out_fields,
                "outSR": "4326",
                "geometryPrecision": "6",
                "f": "geojson",
            }
        ).encode("utf-8")
        req_f = urllib.request.Request(
            f"{layer_url}/query",
            data=q_params,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req_f, timeout=timeout_s, context=ctx) as resp:
                fc = json.loads(resp.read().decode("utf-8"))
            all_features.extend(fc.get("features") or [])
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            if len(chunk_oids) > 1:
                mid = len(chunk_oids) // 2
                _fetch_chunk(chunk_oids[:mid])
                _fetch_chunk(chunk_oids[mid:])
            else:
                # Fallback to Esri JSON if GeoJSON serialization hits ArcGIS 500 on a single huge polygon
                q_esri = urllib.parse.urlencode(
                    {
                        "objectIds": str(chunk_oids[0]),
                        "outFields": out_fields,
                        "outSR": "4326",
                        "geometryPrecision": "5",
                        "f": "json",
                    }
                ).encode("utf-8")
                req_e = urllib.request.Request(
                    f"{layer_url}/query",
                    data=q_esri,
                    headers={"User-Agent": DEFAULT_USER_AGENT},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req_e, timeout=timeout_s, context=ctx) as resp:
                        ej = json.loads(resp.read().decode("utf-8"))
                    for ef in ej.get("features") or []:
                        rings = (ef.get("geometry") or {}).get("rings") or []
                        if rings:
                            all_features.append(
                                {
                                    "type": "Feature",
                                    "properties": ef.get("attributes") or {},
                                    "geometry": {"type": "Polygon", "coordinates": rings},
                                }
                            )
                except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
                    failed_oids.append(chunk_oids[0])

    for start in range(0, len(oids), batch_size):
        _fetch_chunk(oids[start : start + batch_size])

    return {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        "source_layer_url": layer_url,
        "expected_object_ids_count": len(oids),
        "failed_object_ids": failed_oids,
        "features": all_features,
    }


def _load_pilot_geometries_4326() -> dict[str, Any]:
    """Load official Secchia (ITB) and Ombrone Grossetano (ITC) polygons in EPSG:4326."""
    import geopandas as gpd
    from pyproj import Transformer
    from shapely.geometry import shape
    from shapely.ops import transform

    basins_po = gpd.read_file(ADBPO_BASINS_SHP)
    sec_mask = basins_po.apply(
        lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1
    )
    sec_4326 = basins_po[sec_mask].to_crs("EPSG:4326").geometry.union_all()

    sir_gj = json.loads(SIR_BACINI_GEOJSON.read_text(encoding="utf-8"))
    omb_feat = next(
        f for f in sir_gj["features"] if (f["properties"].get("id_stazion") or "").strip() == "TOS01005791"
    )
    t_3003_4326 = Transformer.from_crs("EPSG:3003", "EPSG:4326", always_xy=True).transform
    omb_4326 = transform(t_3003_4326, shape(omb_feat["geometry"]))
    return {"secchia": sec_4326, "ombrone": omb_4326}


def _geom_to_esri_polygon_hull(geom_4326: Any) -> dict[str, Any]:
    """Build a buffered simplified exterior polygon (<= 80 vertices) for ArcGIS spatial filter."""
    simp = geom_4326.buffer(0.005).simplify(0.01, preserve_topology=True)
    if simp.geom_type == "MultiPolygon":
        rings = [list(p.exterior.coords) for p in simp.geoms]
    else:
        rings = [list(simp.exterior.coords)]
    return {
        "rings": [[[round(float(x), 5), round(float(y), 5)] for x, y in ring] for ring in rings],
        "spatialReference": {"wkid": 4326},
    }


def run_downloads() -> None:
    known_sources = _load_known_sources()
    istat_dir = RAW_VEC_DIR / "istat_2021"
    flood_dir = RAW_VEC_DIR / "pgra_flood"
    landslide_dir = RAW_VEC_DIR / "ispra_landslides"
    for d in (istat_dir, flood_dir, landslide_dir):
        d.mkdir(parents=True, exist_ok=True)

    def _already_verified(path: Path) -> bool:
        if not path.is_file() or not Path(f"{path}.manifest.json").is_file():
            return False
        try:
            verify_dataset_bundle(path, known_sources=known_sources, stage="raw")
            return True
        except (GovernanceViolationError, OSError, ValueError):
            return False

    # 1. ISTAT 2021 Basi Territoriali (R03, R08, R09)
    for fname, ds_id, url in ISTAT_2021_ZIPS:
        dest = istat_dir / fname
        if _already_verified(dest):
            print(f"[SKIP verified] {dest.name}: {dest.stat().st_size:,} B", flush=True)
            continue
        out_p, _, prov = download_official_dataset(
            url=url,
            dest_path=dest,
            dataset_id=ds_id,
            source_id="EXP_ISTAT_CENSUS_ACCOUNTS",
            epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
            reference_period="2021",
            license_name="CC-BY-4.0_ISTAT",
            version="2021",
            known_sources=known_sources,
            timeout_s=240,
        )
        print(f"[OK] {out_p.name}: {out_p.stat().st_size:,} B | sha256={prov.sha256[:16]}...", flush=True)

    # 2. ARPAE Emilia-Romagna PGRA hydraulic flood polygons (Secchia bbox, modified 2026)
    arpae_dest = flood_dir / "arpae_pgra_secchia_bbox.geojson"
    if _already_verified(arpae_dest):
        print(f"[SKIP verified] {arpae_dest.name}: {arpae_dest.stat().st_size:,} B", flush=True)
    else:
        out_arpae, _, prov_arpae = download_official_dataset(
            url=ARPAE_PGRA_SECCHIA_URL,
            dest_path=arpae_dest,
            dataset_id="arpae_pgra_hydraulic_hazard_secchia_bbox",
            source_id="HAZ_FLUVIAL_ABD",
            epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
            reference_period="2026",
            license_name="CC-BY-4.0_ARPAE_Emilia_Romagna",
            version="2026-07-28",
            known_sources=known_sources,
            timeout_s=180,
        )
        print(f"[OK] {out_arpae.name}: {out_arpae.stat().st_size:,} B | sha256={prov_arpae.sha256[:16]}...", flush=True)

    # 3. ISPRA National Mosaicatura v4.0 Hydraulic Flood Hazard P3 / P2 / P1 for both pilot basins
    pilot_geoms = _load_pilot_geometries_4326()
    for basin_key, geom_4326 in pilot_geoms.items():
        esri_poly = _geom_to_esri_polygon_hull(geom_4326)
        for layer_id, scen_label in ((0, "p3"), (1, "p2"), (2, "p1")):
            dest = flood_dir / f"ispra_flood_{scen_label}_{basin_key}.geojson"
            if _already_verified(dest):
                print(f"[SKIP verified] {dest.name}: {dest.stat().st_size:,} B", flush=True)
                continue
            layer_url = f"{ISPRA_FLOOD_BASE}/{layer_id}"
            fc = _arcgis_fetch_paginated_geojson(
                layer_url,
                geometry_json=esri_poly,
                geometry_type="esriGeometryPolygon",
                out_fields="objectid,scenario",
                batch_size=10,
                timeout_s=180,
            )
            dest.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
            _, prov = register_raw_file_with_manifest(
                data_path=dest,
                dataset_id=f"ispra_mosaicatura_v4_flood_{scen_label}_{basin_key}",
                source_id="HAZ_FLUVIAL_IDROGEO",
                epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
                url=f"{layer_url}/query",
                reference_period="2017_v4.0_DLgs_49_2010",
                license_name="CC-BY-SA-4.0_ISPRA_IdroGEO",
                version="4.0",
                known_sources=known_sources,
            )
            print(
                f"[OK] {dest.name}: {dest.stat().st_size:,} B "
                f"({len(fc['features'])}/{fc['expected_object_ids_count']} features, "
                f"failed={len(fc['failed_object_ids'])}) | sha256={prov.sha256[:16]}...",
                flush=True,
            )

    # 4. ISPRA PAI 2025 Landslide Hazard (strictly separated from hydraulic flood polygons)
    for basin_key, geom_4326 in pilot_geoms.items():
        dest_fr = landslide_dir / f"ispra_pai_frane_2025_{basin_key}.geojson"
        if _already_verified(dest_fr):
            print(f"[SKIP verified] {dest_fr.name}: {dest_fr.stat().st_size:,} B", flush=True)
            continue
        esri_poly = _geom_to_esri_polygon_hull(geom_4326)
        fc_fr = _arcgis_fetch_paginated_geojson(
            ISPRA_LANDSLIDE_URL,
            geometry_json=esri_poly,
            geometry_type="esriGeometryPolygon",
            out_fields="objectid,per_fr_ita",
            batch_size=500,
            timeout_s=180,
        )
        dest_fr.write_text(json.dumps(fc_fr, ensure_ascii=False), encoding="utf-8")
        _, prov_fr = register_raw_file_with_manifest(
            data_path=dest_fr,
            dataset_id=f"ispra_idrogeo_pai_frane_2025_{basin_key}",
            source_id="HAZ_FLUVIAL_IDROGEO",
            epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
            url=f"{ISPRA_LANDSLIDE_URL}/query",
            reference_period="2025_PAI_Landslide_Mosaicatura",
            license_name="CC-BY-SA-4.0_ISPRA_IdroGEO",
            version="2025",
            known_sources=known_sources,
        )
        print(
            f"[OK] {dest_fr.name}: {dest_fr.stat().st_size:,} B "
            f"({len(fc_fr['features'])}/{fc_fr['expected_object_ids_count']} features, "
            f"failed={len(fc_fr['failed_object_ids'])}) | sha256={prov_fr.sha256[:16]}...",
            flush=True,
        )


def run_inspection() -> dict[str, Any]:
    import os

    os.environ["OGR_GEOJSON_MAX_OBJ_SIZE"] = "0"
    import geopandas as gpd
    from pyproj import Transformer
    from shapely.geometry import shape
    from shapely.ops import transform

    known_sources = _load_known_sources()

    # 1. Verify every raw vector file + SHA-256 manifest in RAW_VEC_DIR
    verified_manifests: list[dict[str, Any]] = []
    for mp in sorted(RAW_VEC_DIR.rglob("*.manifest.json")):
        dp = Path(str(mp).removesuffix(".manifest.json"))
        prov = verify_dataset_bundle(dp, mp, known_sources=known_sources, stage="raw")
        verified_manifests.append(
            {
                "rel_path": str(dp.relative_to(RAW_VEC_DIR)).replace("\\", "/"),
                "dataset_id": prov.dataset_id,
                "source_id": prov.source_id,
                "epistemic_class": prov.epistemic_class.value,
                "bytes": dp.stat().st_size,
                "sha256": prov.sha256,
            }
        )

    # Load verified ISTAT 2025 municipalities + Secchia (ITB) subbasins + Ombrone (ITC) watershed in EPSG:3035
    with zipfile.ZipFile(ISTAT_2025_ZIP) as zf:
        com_shp = next(n for n in zf.namelist() if n.lower().endswith(".shp") and "com" in n.lower())
    com25_3035 = gpd.read_file(f"zip://{ISTAT_2025_ZIP}!{com_shp}").to_crs("EPSG:3035")
    com25_3035["geometry"] = com25_3035.geometry.buffer(0)
    com25_3035["PRO_COM_6"] = com25_3035["PRO_COM_T"].astype(str).str.zfill(6)

    sub_po = gpd.read_file(ADBPO_SUBBASINS_SHP)
    sec_sub_mask = sub_po.apply(lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1)
    sec_sub_3035 = sub_po[sec_sub_mask].to_crs("EPSG:3035").copy()
    sec_sub_3035["geometry"] = sec_sub_3035.geometry.buffer(0)
    sec_union_3035 = sec_sub_3035.geometry.union_all()
    sec_area_km2 = float(sec_union_3035.area / 1e6)

    sir_gj = json.loads(SIR_BACINI_GEOJSON.read_text(encoding="utf-8"))
    omb_feat = next(
        f for f in sir_gj["features"] if (f["properties"].get("id_stazion") or "").strip() == "TOS01005791"
    )
    t_3003_3035 = Transformer.from_crs("EPSG:3003", "EPSG:3035", always_xy=True).transform
    omb_union_3035 = transform(t_3003_3035, shape(omb_feat["geometry"]))
    omb_area_km2 = float(omb_union_3035.area / 1e6)
    omb_sub_3035 = gpd.GeoDataFrame(
        [{"subbasin_id": "TOS01005791", "geometry": omb_union_3035}], crs="EPSG:3035"
    )

    # 2. Audit ISTAT 2021 census sections (R03, R08, R09) & build structural crosswalk LAU x subbasin x sezione
    from shapely.geometry import box as shapely_box

    pilot_union_bounds_box = (
        gpd.GeoSeries([sec_union_3035, omb_union_3035], crs="EPSG:3035")
        .to_crs("EPSG:32632")
        .total_bounds
    )
    pilot_filter_32632 = shapely_box(
        pilot_union_bounds_box[0] - 5000,
        pilot_union_bounds_box[1] - 5000,
        pilot_union_bounds_box[2] + 5000,
        pilot_union_bounds_box[3] + 5000,
    )

    istat_2021_layers: dict[str, Any] = {}
    sez_frames: list[Any] = []
    for fname, _, _ in ISTAT_2021_ZIPS:
        zpath = RAW_VEC_DIR / "istat_2021" / fname
        with zipfile.ZipFile(zpath) as zf:
            shp_members = [n for n in zf.namelist() if n.lower().endswith(".shp")]
            sez_shp = next(
                (n for n in shp_members if "sez" in n.lower() or "r0" in Path(n).name.lower()),
                shp_members[0],
            )
        gdf_r = gpd.read_file(f"zip://{zpath}!{sez_shp}")
        n_invalid = int((~gdf_r.geometry.is_valid).sum())
        cols = [c for c in gdf_r.columns if c != "geometry"]
        istat_2021_layers[fname] = {
            "shapefiles_in_zip": shp_members,
            "loaded_layer": sez_shp,
            "crs": str(gdf_r.crs),
            "n_census_sections": len(gdf_r),
            "n_invalid_geometries": n_invalid,
            "columns": cols,
            "has_embedded_pop21": any(c.upper() in ("POP21", "P1") for c in cols),
        }
        # Spatial pre-filter before reprojection/repair (avoids processing unrelated regional sections)
        filter_poly = (
            gpd.GeoSeries([pilot_filter_32632], crs="EPSG:32632").to_crs(gdf_r.crs).iloc[0]
            if gdf_r.crs
            else pilot_filter_32632
        )
        minx, miny, maxx, maxy = filter_poly.bounds
        cand_r = gdf_r.cx[minx:maxx, miny:maxy].copy()
        if cand_r.empty:
            continue
        gdf_3035 = cand_r.to_crs("EPSG:3035")
        inv_mask = ~gdf_3035.geometry.is_valid
        if inv_mask.any():
            gdf_3035.loc[inv_mask, "geometry"] = gdf_3035.loc[inv_mask, "geometry"].buffer(0)
        pro_col = next(
            (c for cand in ("PRO_COM", "PRO_COM_T") for c in gdf_3035.columns if c.upper() == cand),
            None,
        )
        sez_col = next(
            (c for cand in ("SEZ21_ID", "SEZ21", "SEZ") for c in gdf_3035.columns if c.upper() == cand),
            None,
        )
        pop_col = next(
            (c for cand in ("POP21", "P1") for c in gdf_3035.columns if c.upper() == cand),
            None,
        )
        keep_cols = ["geometry"]
        if pro_col:
            gdf_3035["PRO_COM_21"] = gdf_3035[pro_col].astype(str).str.replace(".0", "", regex=False).str.zfill(6)
            keep_cols.append("PRO_COM_21")
        if sez_col:
            gdf_3035["SEZ21_KEY"] = gdf_3035[sez_col].astype(str)
            keep_cols.append("SEZ21_KEY")
        if pop_col:
            gdf_3035["POP21_NUM"] = gdf_3035[pop_col].astype(float)
            keep_cols.append("POP21_NUM")
        sez_frames.append(gdf_3035[keep_cols])
        print(f"[Inspect] Loaded {fname}: total={len(gdf_r)}, pilot_bbox_cand={len(gdf_3035)}", flush=True)

    import pandas as pd

    all_sez_3035 = gpd.GeoDataFrame(pd.concat(sez_frames, ignore_index=True), crs="EPSG:3035")

    def _build_crosswalk_audit(
        sub_gdf: Any,
        union_geom: Any,
        basin_area_km2: float,
        basin_name: str,
    ) -> dict[str, Any]:
        # Prefilter census sections intersecting basin bounding box
        minx, miny, maxx, maxy = union_geom.bounds
        cand_sez = all_sez_3035.cx[minx:maxx, miny:maxy].copy()
        cand_sez["sez_total_km2"] = cand_sez.geometry.area / 1e6

        inter_sez = gpd.overlay(cand_sez, sub_gdf[["geometry"]], how="intersection")
        inter_sez["inter_km2"] = inter_sez.geometry.area / 1e6
        total_sez_area_km2 = float(inter_sez["inter_km2"].sum())
        mass_diff_pct = abs(total_sez_area_km2 - basin_area_km2) / basin_area_km2 * 100.0

        # Non-sliver census section intersections (>= 100 m2 = 0.0001 km2)
        sig = inter_sez[inter_sez["inter_km2"] >= 0.0001].copy()
        sig["sez_share_in_basin"] = sig["inter_km2"] / sig["sez_total_km2"].clip(lower=1e-9)
        wholly_in = int((sig["sez_share_in_basin"] >= 0.99).sum())
        split_by_divide = int((sig["sez_share_in_basin"] < 0.99).sum())

        # Check 2021 PRO_COM correspondence against ISTAT 2025 LAUs intersecting the basin
        basin_df = gpd.GeoDataFrame([{"geometry": union_geom}], crs="EPSG:3035")
        lau25_inter = gpd.overlay(com25_3035[["PRO_COM_6", "COMUNE", "geometry"]], basin_df, how="intersection")
        lau25_inter["inter_km2"] = lau25_inter.geometry.area / 1e6
        codes_2025 = set(lau25_inter[lau25_inter["inter_km2"] >= 0.01]["PRO_COM_6"])
        codes_2021 = set(sig["PRO_COM_21"].unique()) if "PRO_COM_21" in sig.columns else set()
        in_25_not_21 = sorted(codes_2025 - codes_2021)
        in_21_not_25 = sorted(codes_2021 - codes_2025)

        return {
            "basin": basin_name,
            "official_watershed_area_epsg3035_km2": round(basin_area_km2, 3),
            "census_sections_total_intersected_area_km2": round(total_sez_area_km2, 3),
            "areal_mass_conservation_diff_pct": round(mass_diff_pct, 4),
            "crosswalk_cells_lau_x_subbasin_x_sez_ge_100m2": len(sig),
            "unique_census_sections_intersecting": int(sig["SEZ21_KEY"].nunique()) if "SEZ21_KEY" in sig.columns else len(sig),
            "sections_wholly_inside_ge_99pct": wholly_in,
            "sections_split_by_watershed_divide": split_by_divide,
            "pro_com_2025_count_ge_0_01_km2": len(codes_2025),
            "pro_com_2021_in_crosswalk_count": len(codes_2021),
            "pro_com_in_2025_missing_in_2021_mergers_or_diffs": in_25_not_21,
            "pro_com_in_2021_only_boundary_slivers": in_21_not_25[:15],
            "epistemic_classification_note": (
                "Structural geometry crosswalk only. Any future basin population aggregated across "
                "split census sections remains a STATISTICAL_ESTIMATE; ASIA local units MUST NOT be "
                "allocated using demographic census-section weights."
            ),
        }

    crosswalk_audit = {
        "secchia_itb": _build_crosswalk_audit(sec_sub_3035, sec_union_3035, sec_area_km2, "Secchia (ITB)"),
        "ombrone_itc": _build_crosswalk_audit(omb_sub_3035, omb_union_3035, omb_area_km2, "Ombrone Grossetano (ITC)"),
    }

    # 3. Audit ISPRA v4.0 hydraulic flood vectors & ARPAE PGRA 2026 vectors (geometric overlap check!)
    def _audit_flood_vectors(basin_key: str, union_geom: Any, basin_area_km2: float) -> dict[str, Any]:
        out: dict[str, Any] = {}
        clipped_unions: dict[str, Any] = {}
        for scen in ("p3", "p2", "p1"):
            fpath = RAW_VEC_DIR / "pgra_flood" / f"ispra_flood_{scen}_{basin_key}.geojson"
            raw_meta = json.loads(fpath.read_text(encoding="utf-8"))
            gdf = gpd.read_file(fpath)
            n_invalid = int((~gdf.geometry.is_valid).sum())
            g3035 = gdf.to_crs("EPSG:3035")
            g3035["geometry"] = g3035.geometry.buffer(0)
            clipped = g3035.geometry.intersection(union_geom)
            clipped_non_empty = clipped[~clipped.is_empty]
            u_geom = clipped_non_empty.union_all() if len(clipped_non_empty) else None
            area_km2 = float(u_geom.area / 1e6) if u_geom is not None else 0.0
            clipped_unions[scen] = u_geom
            out[scen] = {
                "file": fpath.name,
                "crs_raw": str(gdf.crs),
                "expected_object_ids_count": raw_meta.get("expected_object_ids_count"),
                "features_downloaded": len(gdf),
                "missing_object_ids_gap": (
                    int(raw_meta.get("expected_object_ids_count", len(gdf))) - len(gdf)
                ),
                "features_intersecting_watershed": len(clipped_non_empty),
                "invalid_geometries_raw": n_invalid,
                "union_area_inside_watershed_km2": round(area_km2, 3),
                "share_of_watershed_pct": round((area_km2 / basin_area_km2) * 100.0, 2),
                "scenario_values": sorted({str(v) for v in gdf["scenario"].dropna().unique()}) if "scenario" in gdf.columns else [],
            }
        # Measure actual geometric overlap between raw P3, P2, P1 vector polygons
        u3, u2, u1 = clipped_unions["p3"], clipped_unions["p2"], clipped_unions["p1"]
        p3_in_p2_pct = (
            round((u3.intersection(u2).area / u3.area) * 100.0, 2)
            if (u3 is not None and u2 is not None and u3.area > 0)
            else 0.0
        )
        p2_in_p1_pct = (
            round((u2.intersection(u1).area / u2.area) * 100.0, 2)
            if (u2 is not None and u1 is not None and u2.area > 0)
            else 0.0
        )
        # Mutually exclusive post-classification union area (P3 union P2 union P1)
        valid_us = [u for u in (u3, u2, u1) if u is not None and not u.is_empty]
        total_union_km2 = float(gpd.GeoSeries(valid_us).union_all().area / 1e6) if valid_us else 0.0
        out["geometric_overlap_verification"] = {
            "pct_of_P3_polygon_inside_P2": p3_in_p2_pct,
            "pct_of_P2_polygon_inside_P1": p2_in_p1_pct,
            "naive_sum_P3_P2_P1_km2": round(sum(out[s]["union_area_inside_watershed_km2"] for s in ("p3", "p2", "p1")), 3),
            "true_disjoint_union_P3_U_P2_U_P1_km2": round(total_union_km2, 3),
            "true_disjoint_union_pct_of_watershed": round((total_union_km2 / basin_area_km2) * 100.0, 2),
        }
        return out

    flood_vectors_audit: dict[str, Any] = {
        "ispra_v4_secchia_itb": _audit_flood_vectors("secchia", sec_union_3035, sec_area_km2),
        "ispra_v4_ombrone_itc": _audit_flood_vectors("ombrone", omb_union_3035, omb_area_km2),
    }

    # Also audit ARPAE Emilia-Romagna PGRA 2026 on Secchia
    arpae_path = RAW_VEC_DIR / "pgra_flood" / "arpae_pgra_secchia_bbox.geojson"
    arpae_gdf = gpd.read_file(arpae_path)
    arpae_3035 = arpae_gdf.to_crs("EPSG:3035")
    arpae_3035["geometry"] = arpae_3035.geometry.buffer(0)
    arpae_inter = arpae_3035[arpae_3035.geometry.intersects(sec_union_3035)].copy()
    cls_col = "classe_pericolosita" if "classe_pericolosita" in arpae_inter.columns else None
    arpae_classes: dict[str, float] = {}
    if cls_col:
        for cls_val, grp in arpae_inter.groupby(cls_col):
            u = grp.geometry.intersection(sec_union_3035).union_all()
            arpae_classes[str(cls_val)] = round(float(u.area / 1e6), 3)
    flood_vectors_audit["arpae_pgra_2026_secchia_itb"] = {
        "file": arpae_path.name,
        "crs_raw": str(arpae_gdf.crs),
        "features_in_bbox": len(arpae_gdf),
        "features_intersecting_secchia": len(arpae_inter),
        "invalid_geometries_raw": int((~arpae_gdf.geometry.is_valid).sum()),
        "years_present": sorted({str(v) for v in arpae_inter["anno"].dropna().unique()}) if "anno" in arpae_inter.columns else [],
        "area_by_classe_pericolosita_km2": arpae_classes,
    }

    # 4. Audit ISPRA PAI 2025 Landslide vectors (strictly separate from floods!)
    landslide_vectors_audit: dict[str, Any] = {}
    for basin_key, union_geom, basin_area_km2 in (
        ("secchia", sec_union_3035, sec_area_km2),
        ("ombrone", omb_union_3035, omb_area_km2),
    ):
        lpath = RAW_VEC_DIR / "ispra_landslides" / f"ispra_pai_frane_2025_{basin_key}.geojson"
        lgdf = gpd.read_file(lpath)
        n_inv = int((~lgdf.geometry.is_valid).sum())
        l3035 = lgdf.to_crs("EPSG:3035")
        inv_l = ~l3035.geometry.is_valid
        if inv_l.any():
            l3035.loc[inv_l, "geometry"] = l3035.loc[inv_l, "geometry"].buffer(0)
        linter = l3035[l3035.geometry.intersects(union_geom)].copy()
        linter = linter.set_geometry(linter.geometry.intersection(union_geom))
        linter = linter[~linter.geometry.is_empty].copy()
        linter["area_km2"] = linter.geometry.area / 1e6

        area_by_cls: dict[str, float] = {
            str(cls_val): round(float(grp["area_km2"].sum()), 3)
            for cls_val, grp in linter.groupby("per_fr_ita")
        }
        sum_cls_km2 = round(sum(area_by_cls.values()), 3)

        # Fast spatial-index pairwise overlap audit between distinct landslide classes
        sjoin_pairs = gpd.sjoin(
            linter[["per_fr_ita", "geometry"]],
            linter[["per_fr_ita", "geometry"]],
            predicate="overlaps",
            how="inner",
        )
        cross_cls_pairs = sjoin_pairs[sjoin_pairs["per_fr_ita_left"] < sjoin_pairs["per_fr_ita_right"]]
        inter_class_overlap_km2 = 0.0
        if not cross_cls_pairs.empty:
            left_geoms = linter.geometry.loc[cross_cls_pairs.index].values
            right_geoms = linter.geometry.loc[cross_cls_pairs["index_right"].values].values
            inter_class_overlap_km2 = float(
                sum(g1.intersection(g2).area for g1, g2 in zip(left_geoms, right_geoms)) / 1e6
            )

        landslide_vectors_audit[basin_key] = {
            "file": lpath.name,
            "hazard_family": "LANDSLIDE_PAI_2025_SEPARATE_FROM_HYDRAULIC_FLOOD",
            "crs_raw": str(lgdf.crs),
            "features_downloaded": len(lgdf),
            "features_intersecting_watershed": len(linter),
            "invalid_geometries_raw": n_inv,
            "area_by_per_fr_ita_km2": area_by_cls,
            "sum_of_class_areas_km2": sum_cls_km2,
            "cross_class_overlapping_polygon_pairs": len(cross_cls_pairs),
            "cross_class_overlap_area_km2": round(inter_class_overlap_km2, 4),
            "cross_class_overlap_ratio_pct": round(
                (inter_class_overlap_km2 / max(sum_cls_km2, 1e-9)) * 100.0, 3
            ),
            "watershed_landslide_sum_share_pct": round((sum_cls_km2 / basin_area_km2) * 100.0, 2),
        }
        print(
            f"[Inspect] Landslide PAI 2025 {basin_key}: intersecting={len(linter)}, "
            f"sum_km2={sum_cls_km2}, cross_cls_overlap_km2={inter_class_overlap_km2:.4f}",
            flush=True,
        )

    result = {
        "scope_note": (
            "Gate 1.3 vectorial acquisition and geospatial preparation only. "
            "No exposure estimation, loss modeling, or risk aggregation is performed."
        ),
        "verified_manifests_count": len(verified_manifests),
        "verified_manifests": verified_manifests,
        "istat_2021_census_sections": istat_2021_layers,
        "crosswalk_lau_x_subbasin_x_census_section": crosswalk_audit,
        "pgra_and_ispra_hydraulic_flood_vectors": flood_vectors_audit,
        "ispra_pai_2025_landslide_vectors_separate": landslide_vectors_audit,
    }

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote Gate 1.3 vectorial inspection to {OUTPUT_JSON}")
    for bk, cw in crosswalk_audit.items():
        print(
            f"[Crosswalk {bk}] sections={cw['unique_census_sections_intersecting']} "
            f"(whole={cw['sections_wholly_inside_ge_99pct']}, split={cw['sections_split_by_watershed_divide']}) | "
            f"mass_diff={cw['areal_mass_conservation_diff_pct']}% | "
            f"2025_missing_in_2021={cw['pro_com_in_2025_missing_in_2021_mergers_or_diffs']}"
        )
    for fk in ("ispra_v4_secchia_itb", "ispra_v4_ombrone_itc"):
        ov = flood_vectors_audit[fk]["geometric_overlap_verification"]
        print(
            f"[Flood {fk}] P3_in_P2={ov['pct_of_P3_polygon_inside_P2']}%, "
            f"P2_in_P1={ov['pct_of_P2_polygon_inside_P1']}%, "
            f"naive_sum={ov['naive_sum_P3_P2_P1_km2']} km² vs true_union={ov['true_disjoint_union_P3_U_P2_U_P1_km2']} km²"
        )
    for lk, lv in landslide_vectors_audit.items():
        print(
            f"[Landslide PAI 2025 {lk}] features={lv['features_intersecting_watershed']}, "
            f"sum_area={lv['sum_of_class_areas_km2']} km² ({lv['watershed_landslide_sum_share_pct']}%), "
            f"cross_class_overlap={lv['cross_class_overlap_ratio_pct']}%"
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Gate 1.3 vectorial acquisition and geospatial prep.")
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--inspect-only", action="store_true")
    args = parser.parse_args()
    if args.download_only:
        run_downloads()
    elif args.inspect_only:
        run_inspection()
    else:
        run_downloads()
        run_inspection()


if __name__ == "__main__":
    main()
