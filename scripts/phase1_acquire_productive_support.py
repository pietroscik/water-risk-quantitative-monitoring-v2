"""Gate 1.3 preliminary productive spatial support acquisition & audit (CORINE + ISPRA Consumo di Suolo).

Acquires and audits official territorial context and artificial-surface layers strictly separated from:
- ISTAT 2021 Census (demographic/residential exposure)
- ISTAT ASIA (productive local units — NEVER allocated with demographic weights)
- Agenzia delle Entrate Catasto (administrative building stock — NEVER market/insurable value)

No exposure valuation, no ASIA disaggregation, no risk modeling, and no dataset_verified promotion.

Usage:
    python scripts/phase1_acquire_productive_support.py --download-only
    python scripts/phase1_acquire_productive_support.py --inspect-only
"""

from __future__ import annotations

import argparse
import json
import math
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import yaml

os.environ["OGR_GEOJSON_MAX_OBJ_SIZE"] = "0"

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
RAW_PROD_DIR = REPO_ROOT / "data" / "raw" / "phase1_productive_support"
ADBPO_BASINS_SHP = (
    REPO_ROOT
    / "data"
    / "raw"
    / "phase1_geometries"
    / "adbpo"
    / "AdbPo_bacini_12nov13_UTMED50.SHP"
)
SIR_BACINI_GEOJSON = (
    REPO_ROOT / "data" / "raw" / "phase1_itc_ombrone" / "sir_toscana_bacini_sottesi_2022.geojson"
)
ISTAT_2025_ZIP = (
    REPO_ROOT / "data" / "raw" / "phase1_geometries" / "istat" / "Limiti01012025_g.zip"
)
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_productive_support_audit.json"

ISPRA_CLC2018_L3_URL = (
    "https://sinacloud.isprambiente.it/arcgisina/rest/services/"
    "corine_land_cover/CorineLandCover/MapServer/5"
)
ISPRA_CS_COMUNALE_2025_URL = (
    "https://sinacloud.isprambiente.it/arcgisina/rest/services/"
    "sina_consumo_suolo/Statistiche_consumo_suolo_2025/MapServer/1"
)
ISPRA_SC_LAEA_2022_111_URL = (
    "https://sinacloud.isprambiente.it/arcgisina/rest/services/"
    "sina_raster/SC_LAEA_2022_v4_1_111_new/ImageServer"
)
SNPA_CS_2026_XLSX_URL = (
    "https://www.snpambiente.it/wp-content/uploads/2026/10/"
    "consumo_suolo_2026_dati_principali-1.xlsx"
)

CLC_LABELS: dict[str, str] = {
    "111": "Continuous urban fabric",
    "112": "Discontinuous urban fabric",
    "121": "Industrial or commercial units",
    "122": "Road and rail networks and associated land",
    "123": "Port areas",
    "124": "Airports",
    "131": "Mineral extraction sites",
    "132": "Dump sites",
    "133": "Construction sites",
    "141": "Green urban areas",
    "142": "Sport and leisure facilities",
    "211": "Non-irrigated arable land",
    "212": "Permanently irrigated land",
    "213": "Rice fields",
    "221": "Vineyards",
    "222": "Fruit trees and berry plantations",
    "223": "Olive groves",
    "231": "Pastures",
    "241": "Annual crops associated with permanent crops",
    "242": "Complex cultivation patterns",
    "243": "Agriculture with significant natural vegetation",
    "244": "Agro-forestry areas",
    "311": "Broad-leaved forest",
    "312": "Coniferous forest",
    "313": "Mixed forest",
    "321": "Natural grasslands",
    "322": "Moors and heathland",
    "323": "Sclerophyllous vegetation",
    "324": "Transitional woodland-shrub",
    "331": "Beaches, dunes, sands",
    "332": "Bare rocks",
    "333": "Sparsely vegetated areas",
    "334": "Burnt areas",
    "335": "Glaciers and perpetual snow",
    "411": "Inland marshes",
    "412": "Peat bogs",
    "421": "Salt marshes",
    "422": "Salines",
    "423": "Intertidal flats",
    "511": "Water courses",
    "512": "Water bodies",
    "521": "Coastal lagoons",
    "522": "Estuaries",
    "523": "Sea and ocean",
}


def _load_known_sources() -> set[str]:
    cfg = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))
    return set(cfg["sources"].keys())


def _load_pilot_geometries() -> dict[str, dict[str, Any]]:
    import geopandas as gpd
    from pyproj import Transformer
    from shapely import make_valid
    from shapely.geometry import shape
    from shapely.ops import transform

    basins_po = gpd.read_file(ADBPO_BASINS_SHP)
    sec_mask = basins_po.apply(lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1)
    sec_4326 = make_valid(basins_po[sec_mask].to_crs("EPSG:4326").geometry.union_all())
    sec_3035 = make_valid(basins_po[sec_mask].to_crs("EPSG:3035").geometry.union_all())

    sir_gj = json.loads(SIR_BACINI_GEOJSON.read_text(encoding="utf-8"))
    omb_feat = next(
        f for f in sir_gj["features"] if (f["properties"].get("id_stazion") or "").strip() == "TOS01005791"
    )
    t_3003_4326 = Transformer.from_crs("EPSG:3003", "EPSG:4326", always_xy=True).transform
    t_3003_3035 = Transformer.from_crs("EPSG:3003", "EPSG:3035", always_xy=True).transform
    omb_raw = shape(omb_feat["geometry"])
    omb_4326 = make_valid(transform(t_3003_4326, omb_raw))
    omb_3035 = make_valid(transform(t_3003_3035, omb_raw))

    return {
        "secchia": {"g4326": sec_4326, "g3035": sec_3035},
        "ombrone": {"g4326": omb_4326, "g3035": omb_3035},
    }


def _pilot_pro_com_sets(pilots: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    import zipfile

    import geopandas as gpd

    with zipfile.ZipFile(ISTAT_2025_ZIP) as zf:
        com_shp = next(n for n in zf.namelist() if n.lower().endswith(".shp") and "com" in n.lower())
    com25 = gpd.read_file(f"zip://{ISTAT_2025_ZIP}!{com_shp}").to_crs("EPSG:3035")
    com25["geometry"] = com25.geometry.buffer(0)
    com25["PRO_COM_6"] = com25["PRO_COM_T"].astype(str).str.zfill(6)

    out: dict[str, list[str]] = {}
    for bkey, gdict in pilots.items():
        b_df = gpd.GeoDataFrame([{"geometry": gdict["g3035"]}], crs="EPSG:3035")
        inter = gpd.overlay(com25[["PRO_COM_6", "COMUNE", "geometry"]], b_df, how="intersection")
        inter["km2"] = inter.geometry.area / 1e6
        codes = sorted(inter[inter["km2"] >= 0.01]["PRO_COM_6"].unique().tolist())
        out[bkey] = codes
    return out


def _geom_to_esri_polygon(geom_4326: Any) -> dict[str, Any]:
    simp = geom_4326.buffer(0.008).simplify(0.01, preserve_topology=True)
    if simp.geom_type == "MultiPolygon":
        rings = [list(p.exterior.coords) for p in simp.geoms]
    else:
        rings = [list(simp.exterior.coords)]
    return {
        "rings": [[[round(float(x), 5), round(float(y), 5)] for x, y in ring] for ring in rings],
        "spatialReference": {"wkid": 4326},
    }


def _arcgis_fetch_geojson(
    layer_url: str,
    *,
    geometry_json: dict[str, Any],
    out_fields: str,
    batch_size: int = 200,
    timeout_s: int = 180,
) -> dict[str, Any]:
    ctx = ssl.create_default_context()
    id_params = urllib.parse.urlencode(
        {
            "geometry": json.dumps(geometry_json),
            "geometryType": "esriGeometryPolygon",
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
        req = urllib.request.Request(
            f"{layer_url}/query",
            data=q_params,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s, context=ctx) as resp:
                fc = json.loads(resp.read().decode("utf-8"))
            all_features.extend(fc.get("features") or [])
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            if len(chunk_oids) > 1:
                mid = len(chunk_oids) // 2
                _fetch_chunk(chunk_oids[:mid])
                _fetch_chunk(chunk_oids[mid:])
            else:
                failed_oids.append(chunk_oids[0])

    for i in range(0, len(oids), batch_size):
        _fetch_chunk(oids[i : i + batch_size])

    return {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        "source_layer_url": layer_url,
        "expected_object_ids_count": len(oids),
        "failed_object_ids": failed_oids,
        "features": all_features,
    }


def _aligned_10m_strips(bounds_3035: tuple[float, float, float, float]) -> list[tuple[str, tuple[int, int, int, int], int, int]]:
    """Snap EPSG:3035 bounds to 10 m grid (aligned to 10m multiples) and split vertically into <= 3800 px strips."""
    minx, miny, maxx, maxy = bounds_3035
    x0 = int(math.floor((minx - 100.0) / 10.0) * 10)
    x1 = int(math.ceil((maxx + 100.0) / 10.0) * 10)
    y0 = int(math.floor((miny - 100.0) / 10.0) * 10)
    y1 = int(math.ceil((maxy + 100.0) / 10.0) * 10)
    width = (x1 - x0) // 10
    total_h = (y1 - y0) // 10
    max_strip_h = 3800
    n_strips = max(1, math.ceil(total_h / max_strip_h))
    strips: list[tuple[str, tuple[int, int, int, int], int, int]] = []
    cur_y = y0
    for idx in range(n_strips):
        remaining_px = (y1 - cur_y) // 10
        h_px = min(max_strip_h, remaining_px) if idx < n_strips - 1 else remaining_px
        next_y = cur_y + h_px * 10
        strips.append((f"strip{idx + 1}", (x0, cur_y, x1, next_y), width, h_px))
        cur_y = next_y
    return strips


def run_downloads() -> None:
    known_sources = _load_known_sources()
    clc_dir = RAW_PROD_DIR / "corine"
    cs_dir = RAW_PROD_DIR / "ispra_consumo_suolo"
    for d in (clc_dir, cs_dir):
        d.mkdir(parents=True, exist_ok=True)

    def _already_verified(path: Path) -> bool:
        if not path.is_file() or not Path(f"{path}.manifest.json").is_file():
            return False
        try:
            verify_dataset_bundle(path, known_sources=known_sources, stage="raw")
            return True
        except (GovernanceViolationError, OSError, ValueError):
            return False

    pilots = _load_pilot_geometries()
    pro_coms = _pilot_pro_com_sets(pilots)
    all_pilot_codes = sorted(set(pro_coms["secchia"]) | set(pro_coms["ombrone"]))

    # 1. CORINE Land Cover 2018 (Level 3 EEA 44-class vector via ISPRA SINAcloud)
    for bkey, gdict in pilots.items():
        dest = clc_dir / f"ispra_clc2018_l3_{bkey}.geojson"
        if _already_verified(dest):
            print(f"[SKIP verified] {dest.name}: {dest.stat().st_size:,} B", flush=True)
            continue
        fc = _arcgis_fetch_geojson(
            ISPRA_CLC2018_L3_URL,
            geometry_json=_geom_to_esri_polygon(gdict["g4326"]),
            out_fields="objectid_1,clc18",
            batch_size=150,
            timeout_s=180,
        )
        dest.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
        _, prov = register_raw_file_with_manifest(
            data_path=dest,
            dataset_id=f"ispra_corine_land_cover_2018_l3_{bkey}",
            source_id="VULN_CLC_ISPRA_LAND",
            epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
            url=f"{ISPRA_CLC2018_L3_URL}/query",
            reference_period="2018",
            license_name="CC-BY-4.0_ISPRA_Copernicus_CLC",
            version="CLC2018_L3",
            known_sources=known_sources,
        )
        print(
            f"[OK] {dest.name}: {dest.stat().st_size:,} B "
            f"({len(fc['features'])}/{fc['expected_object_ids_count']} features, "
            f"failed={len(fc['failed_object_ids'])}) | sha256={prov.sha256[:16]}...",
            flush=True,
        )

    # 2. ISPRA Consumo di Suolo — Municipal official statistics 2025 (2006-2024) for 98 pilot LAUs
    cs_mun_dest = cs_dir / "ispra_consumo_suolo_comunale_2025_pilots.json"
    if _already_verified(cs_mun_dest):
        print(f"[SKIP verified] {cs_mun_dest.name}: {cs_mun_dest.stat().st_size:,} B", flush=True)
    else:
        ctx = ssl.create_default_context()
        where_clause = "pro_com_t IN (" + ",".join(f"'{c}'" for c in all_pilot_codes) + ")"
        params = urllib.parse.urlencode(
            {
                "where": where_clause,
                "outFields": "*",
                "returnGeometry": "false",
                "f": "json",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{ISPRA_CS_COMUNALE_2025_URL}/query",
            data=params,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120, context=ctx) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        cs_mun_dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        _, prov = register_raw_file_with_manifest(
            data_path=cs_mun_dest,
            dataset_id="ispra_consumo_suolo_comunale_2025_pilot_98_laus",
            source_id="VULN_CLC_ISPRA_LAND",
            epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
            url=f"{ISPRA_CS_COMUNALE_2025_URL}/query",
            reference_period="2006-2024_edition_2025",
            license_name="CC-BY-4.0_ISPRA_SNPA",
            version="2025_RDN",
            known_sources=known_sources,
        )
        print(
            f"[OK] {cs_mun_dest.name}: {cs_mun_dest.stat().st_size:,} B "
            f"(records={len(payload.get('features', []))}) | sha256={prov.sha256[:16]}...",
            flush=True,
        )

    # 3. SNPA/ISPRA Consumo di Suolo 2026 official summary workbook (XLSX)
    snpa_dest = cs_dir / "snpa_consumo_suolo_2026_dati_principali.xlsx"
    if _already_verified(snpa_dest):
        print(f"[SKIP verified] {snpa_dest.name}: {snpa_dest.stat().st_size:,} B", flush=True)
    else:
        out_p, _, prov = download_official_dataset(
            url=SNPA_CS_2026_XLSX_URL,
            dest_path=snpa_dest,
            dataset_id="snpa_ispra_consumo_suolo_2026_dati_principali",
            source_id="VULN_CLC_ISPRA_LAND",
            epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
            reference_period="2006-2025_edition_2026",
            license_name="CC-BY-4.0_ISPRA_SNPA",
            version="2026-10",
            known_sources=known_sources,
            timeout_s=180,
        )
        print(f"[OK] {out_p.name}: {out_p.stat().st_size:,} B | sha256={prov.sha256[:16]}...", flush=True)

    # 4. ISPRA 10 m Raster SC_LAEA_2022_v4_1_111_new (EPSG:3035, class 111 permanent buildings)
    for bkey, gdict in pilots.items():
        strips = _aligned_10m_strips(gdict["g3035"].bounds)
        for label, (x0, y0, x1, y1), width, height in strips:
            dest = cs_dir / f"ispra_sc_laea_2022_111_{bkey}_{label}.tif"
            if _already_verified(dest):
                print(f"[SKIP verified] {dest.name}: {dest.stat().st_size:,} B", flush=True)
                continue
            qs = urllib.parse.urlencode(
                {
                    "bbox": f"{x0},{y0},{x1},{y1}",
                    "bboxSR": "3035",
                    "imageSR": "3035",
                    "size": f"{width},{height}",
                    "format": "tiff",
                    "pixelType": "U8",
                    "noData": "0",
                    "interpolation": "RSP_NearestNeighbor",
                    "f": "image",
                }
            )
            url = f"{ISPRA_SC_LAEA_2022_111_URL}/exportImage?{qs}"
            out_p, _, prov = download_official_dataset(
                url=url,
                dest_path=dest,
                dataset_id=f"ispra_sc_laea_2022_class111_buildings_10m_{bkey}_{label}",
                source_id="VULN_CLC_ISPRA_LAND",
                epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
                reference_period="2022_v4_1_class_111_only",
                license_name="CC-BY-4.0_ISPRA_SINA",
                version="2022_v4_1_111",
                known_sources=known_sources,
                timeout_s=240,
            )
            print(
                f"[OK] {out_p.name}: {out_p.stat().st_size:,} B ({width}x{height} px @ 10m) | sha256={prov.sha256[:16]}...",
                flush=True,
            )


def run_inspection() -> dict[str, Any]:
    import geopandas as gpd
    import numpy as np
    import openpyxl
    import rasterio
    from rasterio.features import geometry_mask
    from shapely import make_valid

    known_sources = _load_known_sources()

    # Pre-check raw availability to distinguish NOT_ACQUIRED_RAW_ABSENT from MISSING_VALUES_IN_DATA
    base_required = [ADBPO_BASINS_SHP, SIR_BACINI_GEOJSON, ISTAT_2025_ZIP]
    manifest_paths = sorted(RAW_PROD_DIR.rglob("*.manifest.json"))
    expected_raws = base_required + [Path(str(mp).removesuffix(".manifest.json")) for mp in manifest_paths]
    input_status = {
        str(p.relative_to(REPO_ROOT)).replace("\\", "/"): (
            "ACQUIRED_AND_PRESENT" if p.is_file() else "NOT_ACQUIRED_RAW_ABSENT"
        )
        for p in expected_raws
    }
    absent = [k for k, v in input_status.items() if v != "ACQUIRED_AND_PRESENT"]
    if not manifest_paths or absent:
        not_exec = {
            "execution_status": "CHECK_NOT_EXECUTABLE",
            "reason": (
                "Required raw datasets or manifests are NOT_ACQUIRED_RAW_ABSENT on disk "
                "(distinct from missing values inside acquired datasets)."
            ),
            "absent_raw_files": absent,
            "input_status": input_status,
        }
        OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_JSON.write_text(json.dumps(not_exec, indent=2, ensure_ascii=False), encoding="utf-8")
        raise SystemExit(
            f"CHECK_NOT_EXECUTABLE: {len(absent)} raw file(s) NOT_ACQUIRED_RAW_ABSENT on disk: {absent}"
        )

    pilots = _load_pilot_geometries()
    pro_coms = _pilot_pro_com_sets(pilots)

    # 1. Verify every raw file + SHA-256 manifest in RAW_PROD_DIR
    verified_manifests: list[dict[str, Any]] = []
    for mp in manifest_paths:
        dp = Path(str(mp).removesuffix(".manifest.json"))
        prov = verify_dataset_bundle(dp, mp, known_sources=known_sources, stage="raw")
        verified_manifests.append(
            {
                "rel_path": str(dp.relative_to(REPO_ROOT)).replace("\\", "/"),
                "dataset_id": prov.dataset_id,
                "source_id": prov.source_id,
                "epistemic_class": prov.epistemic_class.value,
                "version": prov.version,
                "size_bytes": dp.stat().st_size,
                "sha256": prov.sha256,
            }
        )

    # 2. Audit CORINE Land Cover 2018 (Level 3) on Secchia & Ombrone in EPSG:3035
    clc_audit: dict[str, Any] = {}
    for bkey, gdict in pilots.items():
        b_union = gdict["g3035"]
        b_area_km2 = float(b_union.area / 1e6)
        fpath = RAW_PROD_DIR / "corine" / f"ispra_clc2018_l3_{bkey}.geojson"
        raw_meta = json.loads(fpath.read_text(encoding="utf-8"))
        gdf = gpd.read_file(fpath)
        inv_raw = int((~gdf.geometry.is_valid).sum())
        g3035 = gdf.to_crs("EPSG:3035").copy()
        inv_3035 = int((~g3035.geometry.is_valid).sum())
        if inv_3035:
            g3035["geometry"] = g3035.geometry.apply(lambda g: make_valid(g) if not g.is_valid else g)

        inter = g3035[g3035.geometry.intersects(b_union)].copy()
        inter = inter.set_geometry(inter.geometry.intersection(b_union))
        inter = inter[~inter.geometry.is_empty].copy()
        inter["km2"] = inter.geometry.area / 1e6
        inter["clc_code"] = inter["clc18"].astype(str).str.strip().str[:3]
        inter["clc_level1"] = inter["clc_code"].str[:1]

        sum_km2 = float(inter["km2"].sum())
        union_km2 = float(inter.geometry.union_all().area / 1e6)
        gap_km2 = float(b_union.difference(inter.geometry.union_all()).area / 1e6)

        l1_map = {
            "1": "1_Artificial_surfaces",
            "2": "2_Agricultural_areas",
            "3": "3_Forest_and_seminatural",
            "4": "4_Wetlands",
            "5": "5_Water_bodies",
        }
        level1_breakdown = {}
        for k, grp in inter.groupby("clc_level1"):
            akm2 = float(grp["km2"].sum())
            level1_breakdown[l1_map.get(str(k), str(k))] = {
                "area_km2": round(akm2, 4),
                "share_of_watershed_pct": round((akm2 / b_area_km2) * 100.0, 2),
            }

        artificial = inter[inter["clc_level1"] == "1"]
        artificial_detail = {}
        for code, grp in artificial.groupby("clc_code"):
            akm2 = float(grp["km2"].sum())
            artificial_detail[str(code)] = {
                "label": CLC_LABELS.get(str(code), "Unknown"),
                "area_km2": round(akm2, 4),
                "share_of_watershed_pct": round((akm2 / b_area_km2) * 100.0, 3),
            }

        clc_audit[bkey] = {
            "file": fpath.name,
            "expected_object_ids_count": raw_meta.get("expected_object_ids_count"),
            "features_downloaded": len(gdf),
            "failed_object_ids": raw_meta.get("failed_object_ids", []),
            "features_intersecting_watershed": len(inter),
            "invalid_raw_crs": inv_raw,
            "invalid_epsg3035_before_repair": inv_3035,
            "watershed_area_km2": round(b_area_km2, 4),
            "clc_union_area_km2": round(union_km2, 4),
            "clc_sum_area_km2": round(sum_km2, 4),
            "uncovered_gap_km2": round(gap_km2, 6),
            "overlap_excess_km2": round(sum_km2 - union_km2, 6),
            "level1_breakdown": level1_breakdown,
            "artificial_level3_breakdown": artificial_detail,
            "epistemic_role": (
                "Territorial land-cover context (25 ha MMU, 2018). Distinguishes class 121 "
                "(industrial/commercial units) from 111/112 (urban fabric) and agricultural/natural classes; "
                "does NOT identify individual ASIA productive local units."
            ),
        }
        print(
            f"[CLC 2018 {bkey}] features={len(inter)} | gap={gap_km2*1e6:.1f} m2 | "
            f"artificial={level1_breakdown.get('1_Artificial_surfaces', {}).get('area_km2', 0):.2f} km2 "
            f"(121_ind_comm={artificial_detail.get('121', {}).get('area_km2', 0):.2f} km2)",
            flush=True,
        )

    # 3. Audit ISPRA Consumo di Suolo Municipal 2025 (2006-2024)
    cs_mun_path = RAW_PROD_DIR / "ispra_consumo_suolo" / "ispra_consumo_suolo_comunale_2025_pilots.json"
    cs_payload = json.loads(cs_mun_path.read_text(encoding="utf-8"))
    attrs = [f["attributes"] for f in cs_payload.get("features", [])]
    by_code = {str(a.get("pro_com_t") or str(a.get("pro_com")).zfill(6)).zfill(6): a for a in attrs}

    cs_mun_audit: dict[str, Any] = {}
    for bkey in ("secchia", "ombrone"):
        expected = set(pro_coms[bkey])
        present = expected & set(by_code.keys())
        missing = sorted(expected - present)
        recs = [by_code[c] for c in sorted(present)]
        c24 = [r.get("csuolo1_24") for r in recs]
        c06 = [r.get("csuolo1_06") for r in recs]
        c23 = [r.get("csuolo1_23") for r in recs]
        p24 = [r.get("csuolo4_24") for r in recs]
        null_c24 = sum(v is None for v in c24)
        valid_c24 = [float(v) for v in c24 if v is not None]
        valid_c06 = [float(v) for v in c06 if v is not None]
        valid_c23 = [float(v) for v in c23 if v is not None]
        valid_p24 = [float(v) for v in p24 if v is not None]
        cs_mun_audit[bkey] = {
            "expected_pilot_laus": len(expected),
            "matched_pilot_laus": len(present),
            "missing_pro_com": missing,
            "null_csuolo1_24_count": null_c24,
            "sum_municipal_consumed_soil_2006_ha_full_laus": round(sum(valid_c06), 2),
            "sum_municipal_consumed_soil_2023_ha_full_laus": round(sum(valid_c23), 2),
            "sum_municipal_consumed_soil_2024_ha_full_laus": round(sum(valid_c24), 2),
            "net_change_2006_2024_ha_full_laus": round(sum(valid_c24) - sum(valid_c06), 2),
            "net_change_2023_2024_ha_full_laus": round(sum(valid_c24) - sum(valid_c23), 2),
            "min_max_municipal_consumed_share_2024_pct": (
                [round(min(valid_p24), 2), round(max(valid_p24), 2)] if valid_p24 else []
            ),
            "note": (
                "Municipal totals refer to FULL administrative territories of intersecting LAUs "
                "(not yet clipped to watershed divide); NOT equivalent to economic or insurable value."
            ),
        }
        print(
            f"[ISPRA CS Mun 2025 {bkey}] matched={len(present)}/{len(expected)} | "
            f"2024_ha={sum(valid_c24):.1f} (+{sum(valid_c24)-sum(valid_c06):.1f} ha vs 2006) | nulls={null_c24}",
            flush=True,
        )

    # 4. Audit SNPA 2026 XLSX workbook structure
    snpa_path = RAW_PROD_DIR / "ispra_consumo_suolo" / "snpa_consumo_suolo_2026_dati_principali.xlsx"
    wb = openpyxl.load_workbook(snpa_path, read_only=True, data_only=True)
    sheet_summaries: dict[str, Any] = {}
    for sname in wb.sheetnames:
        ws = wb[sname]
        rows_preview = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i < 5:
                rows_preview.append([str(v)[:60] if v is not None else None for v in row[:10]])
            else:
                break
        sheet_summaries[sname] = {
            "max_row": ws.max_row,
            "max_column": ws.max_column,
            "preview_first_rows": rows_preview,
        }
    wb.close()

    # 5. Audit ISPRA 10 m Raster SC_LAEA_2022_v4_1_111_new (EPSG:3035, class 111 buildings)
    raster_audit: dict[str, Any] = {}
    for bkey, gdict in pilots.items():
        b_union = gdict["g3035"]
        b_area_km2 = float(b_union.area / 1e6)
        tifs = sorted((RAW_PROD_DIR / "ispra_consumo_suolo").glob(f"ispra_sc_laea_2022_111_{bkey}_strip*.tif"))
        tile_reports = []
        total_inside_pixels = 0
        total_class111_pixels_inside = 0
        distinct_vals_all: set[int] = set()
        for tp in tifs:
            with rasterio.open(tp) as src:
                arr = src.read(1)
                distinct_vals = sorted(int(v) for v in np.unique(arr))
                distinct_vals_all.update(distinct_vals)
                # Mask True outside watershed, False inside watershed
                outside_mask = geometry_mask(
                    [b_union],
                    out_shape=arr.shape,
                    transform=src.transform,
                    invert=False,
                    all_touched=False,
                )
                inside = ~outside_mask
                n_in = int(inside.sum())
                n_111 = int(((arr == 111) & inside).sum())
                total_inside_pixels += n_in
                total_class111_pixels_inside += n_111
                tile_reports.append(
                    {
                        "file": tp.name,
                        "crs": str(src.crs),
                        "pixel_size_m": [round(abs(src.transform.a), 3), round(abs(src.transform.e), 3)],
                        "shape_px": [src.height, src.width],
                        "bounds_3035": [round(x, 1) for x in src.bounds],
                        "distinct_pixel_values": distinct_vals,
                        "watershed_pixels_in_strip": n_in,
                        "class_111_pixels_in_watershed": n_111,
                    }
                )
        area_111_km2 = (total_class111_pixels_inside * 100.0) / 1e6  # 10m x 10m = 100 m2
        raster_cov_km2 = (total_inside_pixels * 100.0) / 1e6
        raster_audit[bkey] = {
            "layer_name": "SC_LAEA_2022_v4_1_111_new (ISPRA SINAcloud ImageServer)",
            "resolution_m": 10.0,
            "crs": "EPSG:3035",
            "tiles": tile_reports,
            "distinct_pixel_values_across_tiles": sorted(distinct_vals_all),
            "rasterized_watershed_area_km2": round(raster_cov_km2, 4),
            "watershed_area_diff_vs_vector_pct": round(
                abs(raster_cov_km2 - b_area_km2) / b_area_km2 * 100.0, 4
            ),
            "class_111_building_footprint_pixels_inside": total_class111_pixels_inside,
            "class_111_building_footprint_area_km2": round(area_111_km2, 4),
            "class_111_share_of_watershed_pct": round((area_111_km2 / b_area_km2) * 100.0, 3),
            "semantic_limitation_note": (
                "SC_LAEA_2022_v4_1_111_new contains ONLY ISPRA class 111 (permanent impermeable buildings "
                "at 10 m resolution), NOT total consumed soil (which also includes roads, parking lots, "
                "extraction sites, etc.). It is an impervious building-footprint spatial support, NOT an "
                "economic valuation or ASIA local-unit count."
            ),
        }
        print(
            f"[ISPRA 10m Class 111 {bkey}] tiles={len(tifs)} | vals={sorted(distinct_vals_all)} | "
            f"class111={area_111_km2:.3f} km2 ({(area_111_km2/b_area_km2)*100:.2f}% of watershed) | "
            f"raster_area_diff={abs(raster_cov_km2-b_area_km2)/b_area_km2*100:.4f}%",
            flush=True,
        )

    result = {
        "scope_note": (
            "Gate 1.3 preliminary productive spatial support acquisition & audit (CORINE Land Cover 2018 + "
            "ISPRA Consumo di Suolo). Strictly separated from ISTAT Census, ISTAT ASIA, and AdE Catasto. "
            "No ASIA disaggregation, no demographic weights applied to ASIA, no economic valuation, "
            "no risk modeling, and no dataset_verified=true promotion."
        ),
        "verified_manifests_count": len(verified_manifests),
        "verified_manifests": verified_manifests,
        "corine_land_cover_2018_l3_audit": clc_audit,
        "ispra_consumo_suolo_municipal_2025_audit": cs_mun_audit,
        "snpa_consumo_suolo_2026_xlsx_structure": {
            "file": snpa_path.name,
            "sheets": sheet_summaries,
        },
        "ispra_10m_class111_building_footprint_raster_audit": raster_audit,
    }
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote productive support audit to {OUTPUT_JSON}", flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Gate 1.3 productive support acquisition and audit.")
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
