"""Phase 1.1 reproducible acquisition and geospatial inspection of official pilot geometries.

Downloads official raw archives into data/raw/phase1_geometries/ with mandatory
SHA-256 provenance manifests (*.manifest.json), then inspects CRS, geometry validity,
attributes, and ISTAT 2025 intersections for Secchia (ITB) and Sele (ITF).
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from water_risk.acquisition.downloader import download_official_dataset
from water_risk.contracts import EpistemicClass

RAW_GEO_DIR = REPO_ROOT / "data" / "raw" / "phase1_geometries"
OUT_JSON = REPO_ROOT / "outputs" / "phase1_geometry_inspection.json"

DOWNLOAD_SPECS = [
    {
        "dataset_id": "istat_confini_amministrativi_2025_gen",
        "source_id": "GEO_ISTAT_BOUNDARIES",
        "epistemic_class": EpistemicClass.DIRECT_OBSERVATION,
        "url": "https://www.istat.it/storage/cartografia/confini_amministrativi/generalizzati/2025/Limiti01012025_g.zip",
        "rel_dest": "istat/Limiti01012025_g.zip",
        "reference_period": "2025-01-01",
        "license_name": "CC-BY-4.0",
        "version": "ISTAT_2025_generalized",
    },
    *[
        {
            "dataset_id": f"adbpo_sottobacini_2013_{ext.lower()}",
            "source_id": "HAZ_FLUVIAL_ABD",
            "epistemic_class": EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
            "url": f"https://www.adbpo.it/download/BaciniIdrografici/AdbPo_sottobac_12nov13_UTMED50.{ext}",
            "rel_dest": f"adbpo/AdbPo_sottobac_12nov13_UTMED50.{ext}",
            "reference_period": "2013-11-12",
            "license_name": "open_institutional_adbpo",
            "version": "AdBPo_2013-11-12_UTMED50",
        }
        for ext in ("SHP", "dbf", "shx", "prj")
    ],
    *[
        {
            "dataset_id": f"adbpo_bacini_2013_{ext.lower()}",
            "source_id": "HAZ_FLUVIAL_ABD",
            "epistemic_class": EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
            "url": f"https://www.adbpo.it/download/BaciniIdrografici/AdbPo_bacini_12nov13_UTMED50.{ext}",
            "rel_dest": f"adbpo/AdbPo_bacini_12nov13_UTMED50.{ext}",
            "reference_period": "2013-11-12",
            "license_name": "open_institutional_adbpo",
            "version": "AdBPo_2013-11-12_UTMED50",
        }
        for ext in ("SHP", "dbf", "shx", "prj")
    ],
    {
        "dataset_id": "adbam_uom_sele_pai_ri_fasce_fluviali",
        "source_id": "HAZ_FLUVIAL_ABD",
        "epistemic_class": EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        "url": "https://www.distrettoappenninomeridionale.it/images/_PAI/EX%20ADB%20INTERR%20SELE%20-%20PAI-RI%20Fasce%20fluviali.zip",
        "rel_dest": "adbam/EX_ADB_INTERR_SELE_PAI_RI_Fasce_fluviali.zip",
        "reference_period": "PAI-RI_UoM_Sele",
        "license_name": "open_institutional_adbam",
        "version": "AdBAM_UoM_Sele_PAI_RI",
    },
]


def load_known_sources() -> set[str]:
    cfg = yaml.safe_load((REPO_ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))
    return set(cfg["sources"].keys())


def acquire_all() -> dict[str, dict]:
    known = load_known_sources()
    downloaded: dict[str, dict] = {}
    for spec in DOWNLOAD_SPECS:
        dest = RAW_GEO_DIR / spec["rel_dest"]
        data_path, manifest_path, prov = download_official_dataset(
            url=spec["url"],
            dest_path=dest,
            dataset_id=spec["dataset_id"],
            source_id=spec["source_id"],
            epistemic_class=spec["epistemic_class"],
            reference_period=spec["reference_period"],
            license_name=spec["license_name"],
            version=spec["version"],
            known_sources=known,
            timeout_s=120,
        )
        downloaded[spec["dataset_id"]] = {
            "path": str(data_path.relative_to(REPO_ROOT)),
            "manifest": str(manifest_path.relative_to(REPO_ROOT)),
            "size_bytes": data_path.stat().st_size,
            "sha256": prov.sha256,
            "url": prov.url,
        }
        print(f"OK {spec['dataset_id']} ({data_path.stat().st_size:,} B) sha256={prov.sha256[:12]}...")
    return downloaded


def inspect_geometries(downloaded: dict[str, dict]) -> dict:
    import geopandas as gpd

    summary: dict = {"downloaded_files": downloaded}

    # 1. Inspect ISTAT 2025 zip contents & Comuni layer
    istat_zip = RAW_GEO_DIR / "istat/Limiti01012025_g.zip"
    with zipfile.ZipFile(istat_zip) as zf:
        shp_members = [n for n in zf.namelist() if n.lower().endswith(".shp")]
    com_shp = next(n for n in shp_members if "com" in n.lower())
    com_gdf = gpd.read_file(f"zip://{istat_zip}!{com_shp}")
    com_3035 = com_gdf.to_crs("EPSG:3035")
    summary["istat_2025"] = {
        "shapefiles_in_zip": shp_members,
        "comuni_layer": com_shp,
        "n_comuni": len(com_gdf),
        "crs": str(com_gdf.crs),
        "columns": list(com_gdf.columns),
        "n_invalid_geometries": int((~com_gdf.geometry.is_valid).sum()),
    }
    print(f"\n[ISTAT 2025] comuni={len(com_gdf)} crs={com_gdf.crs} invalid={summary['istat_2025']['n_invalid_geometries']}")

    # 2. Inspect AdBPo subbasins & basins -> locate Secchia
    for key, fname in (
        ("adbpo_sottobacini", "adbpo/AdbPo_sottobac_12nov13_UTMED50.SHP"),
        ("adbpo_bacini", "adbpo/AdbPo_bacini_12nov13_UTMED50.SHP"),
    ):
        gdf = gpd.read_file(RAW_GEO_DIR / fname)
        text_cols = [c for c in gdf.columns if c != "geometry"]
        mask = gdf[text_cols].astype(str).apply(lambda s: s.str.contains("secchia", case=False, na=False)).any(axis=1)
        sec = gdf[mask]
        sec_3035 = sec.to_crs("EPSG:3035") if not sec.empty else sec
        info = {
            "n_features": len(gdf),
            "crs": str(gdf.crs),
            "columns": text_cols,
            "n_invalid_geometries": int((~gdf.geometry.is_valid).sum()),
            "secchia_matches": len(sec),
            "secchia_area_km2_epsg3035": round(float(sec_3035.geometry.area.sum() / 1e6), 2) if not sec.empty else 0.0,
            "secchia_records": sec[text_cols].head(10).to_dict(orient="records"),
        }
        if not sec.empty:
            inter = gpd.sjoin(com_3035, sec_3035[["geometry"]], predicate="intersects")
            reg_col = next((c for c in com_3035.columns if c.upper() == "COD_REG"), None)
            prov_col = next((c for c in com_3035.columns if c.upper() in ("COD_PROV", "COD_UTS")), None)
            com_col = next((c for c in com_3035.columns if c.upper() in ("PRO_COM_T", "PRO_COM")), None)
            info["secchia_istat_2025_intersection"] = {
                "n_comuni_intersecting": int(inter[com_col].nunique()) if com_col else len(inter),
                "cod_reg_values": sorted({str(v).zfill(2) for v in inter[reg_col].unique()}) if reg_col else [],
                "cod_prov_values": sorted({str(v).zfill(3) for v in inter[prov_col].unique()}) if prov_col else [],
            }
        summary[key] = info
        print(f"[{key}] features={len(gdf)} crs={gdf.crs} secchia_matches={len(sec)} area_km2={info['secchia_area_km2_epsg3035']}")

    # 3. Inspect AdBAM Sele PAI-RI zip
    sele_zip = RAW_GEO_DIR / "adbam/EX_ADB_INTERR_SELE_PAI_RI_Fasce_fluviali.zip"
    with zipfile.ZipFile(sele_zip) as zf:
        sele_members = zf.namelist()
        sele_shps = [n for n in sele_members if n.lower().endswith(".shp")]
    sele_info: dict = {"zip_members_count": len(sele_members), "shapefiles": sele_shps, "layers": []}
    for shp in sele_shps[:5]:
        sgdf = gpd.read_file(f"zip://{sele_zip}!{shp}")
        sgdf_3035 = sgdf.to_crs("EPSG:3035") if sgdf.crs else sgdf
        layer_entry: dict = {
            "layer": shp,
            "n_features": len(sgdf),
            "crs": str(sgdf.crs),
            "columns": [c for c in sgdf.columns if c != "geometry"],
            "area_km2_epsg3035": round(float(sgdf_3035.geometry.area.sum() / 1e6), 2) if sgdf.crs else None,
        }
        if sgdf.crs:
            inter = gpd.sjoin(com_3035, sgdf_3035[["geometry"]], predicate="intersects")
            reg_col = next((c for c in com_3035.columns if c.upper() == "COD_REG"), None)
            com_col = next((c for c in com_3035.columns if c.upper() in ("PRO_COM_T", "PRO_COM")), None)
            layer_entry["istat_2025_intersection"] = {
                "n_comuni_intersecting": int(inter[com_col].nunique()) if com_col else len(inter),
                "cod_reg_values": sorted({str(v).zfill(2) for v in inter[reg_col].unique()}) if reg_col else [],
            }
        sele_info["layers"].append(layer_entry)
    summary["adbam_sele_pai_ri"] = sele_info
    print(f"[AdBAM Sele PAI-RI] shapefiles={sele_shps}")

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved inspection report to {OUT_JSON}")
    return summary


def main() -> int:
    download_only = "--download-only" in sys.argv
    inspect_only = "--inspect-only" in sys.argv
    downloaded: dict[str, dict] = {}
    if not inspect_only:
        downloaded = acquire_all()
    else:
        for spec in DOWNLOAD_SPECS:
            dest = RAW_GEO_DIR / spec["rel_dest"]
            manifest = Path(f"{dest}.manifest.json")
            prov = json.loads(manifest.read_text(encoding="utf-8"))
            downloaded[spec["dataset_id"]] = {
                "path": str(dest.relative_to(REPO_ROOT)),
                "manifest": str(manifest.relative_to(REPO_ROOT)),
                "size_bytes": dest.stat().st_size,
                "sha256": prov["sha256"],
                "url": prov["url"],
            }
    if not download_only:
        inspect_geometries(downloaded)
    return 0


if __name__ == "__main__":
    sys.exit(main())
