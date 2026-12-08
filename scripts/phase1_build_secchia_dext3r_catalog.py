"""Build and verify the deterministic ARPAE Dext3r target station catalog for Secchia (ITB).

Reads ONLY immutable, SHA-256-verified raw inputs under data/raw/:
  - data/raw/phase1_geometries/adbpo/AdbPo_bacini_12nov13_UTMED50.SHP
  - data/raw/phase1_hydrometeo/secchia_itb/dext3r_stations.json
  - data/raw/phase1_hydrometeo/secchia_itb/dext3r_variables.json
  - data/raw/phase1_hydrometeo/secchia_itb/dext3r_archivesummary.json

Applies the strict dual inclusion criterion for every cataloged series:
  POINT_IN_OFFICIAL_ADBPO_SECCHIA_POLYGON_AND_CATALOG_BASIN_TAG_SECCHIA (checked in EPSG:3035).

Keeps simnpr and idrost precipitation archives strictly separate and marks B13215 water level
as non-convertible to discharge without a documented rating curve.

Usage:
    python scripts/phase1_build_secchia_dext3r_catalog.py
    python scripts/phase1_build_secchia_dext3r_catalog.py --check
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from water_risk.contracts import verify_dataset_bundle

SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
ADBPO_BASINS_SHP = (
    REPO_ROOT / "data" / "raw" / "phase1_geometries" / "adbpo" / "AdbPo_bacini_12nov13_UTMED50.SHP"
)
DEXT3R_RAW_DIR = REPO_ROOT / "data" / "raw" / "phase1_hydrometeo" / "secchia_itb"
OUTPUT_YAML = REPO_ROOT / "config" / "gate12_secchia_dext3r_target_catalog.yaml"

INCLUSION_CRITERION = "POINT_IN_OFFICIAL_ADBPO_SECCHIA_POLYGON_AND_CATALOG_BASIN_TAG_SECCHIA"


def _verify_raw_inputs() -> dict[str, str]:
    """Verify SHA-256 manifests of all raw catalog and watershed inputs before generation."""
    known_sources = set(yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"].keys())
    inputs = {
        "adbpo_basins_shp": ADBPO_BASINS_SHP,
        "dext3r_stations_json": DEXT3R_RAW_DIR / "dext3r_stations.json",
        "dext3r_variables_json": DEXT3R_RAW_DIR / "dext3r_variables.json",
        "dext3r_archivesummary_json": DEXT3R_RAW_DIR / "dext3r_archivesummary.json",
    }
    verified_hashes: dict[str, str] = {}
    for key, path in inputs.items():
        prov = verify_dataset_bundle(path, known_sources=known_sources, stage="raw")
        verified_hashes[key] = prov.sha256
    return verified_hashes


def render_secchia_catalog_yaml() -> str:
    """Build deterministic YAML text for config/gate12_secchia_dext3r_target_catalog.yaml."""
    import geopandas as gpd
    from shapely.geometry import Point

    verified_hashes = _verify_raw_inputs()

    bac = gpd.read_file(ADBPO_BASINS_SHP)
    sec_row = bac[bac.apply(lambda r: "SECCHIA" in str(r.to_dict()).upper(), axis=1)]
    ws_3035 = sec_row.to_crs("EPSG:3035").union_all()
    ws_area_km2 = round(float(ws_3035.area) / 1e6, 2)

    sts: dict[str, dict[str, Any]] = {
        s["id"]: s
        for s in json.loads((DEXT3R_RAW_DIR / "dext3r_stations.json").read_text(encoding="utf-8"))
    }
    sums: list[dict[str, Any]] = json.loads(
        (DEXT3R_RAW_DIR / "dext3r_archivesummary.json").read_text(encoding="utf-8")
    )

    discharge_rows: list[dict[str, Any]] = []
    rain_simnpr_rows: list[dict[str, Any]] = []
    rain_idrost_rows: list[dict[str, Any]] = []
    water_level_rows: list[dict[str, Any]] = []

    for item in sums:
        var = str(item["variable"])
        st = sts.get(str(item["station"]))
        if not st or not st.get("geometry"):
            continue
        lon, lat = st["geometry"]["coordinates"][:2]
        pt_3035 = gpd.GeoSeries([Point(lon, lat)], crs="EPSG:4326").to_crs("EPSG:3035").iloc[0]
        in_ws = bool(ws_3035.contains(pt_3035))
        bname = str((st.get("basin") or {}).get("name") or "")
        if not (in_ws and bname.upper() == "SECCHIA"):
            continue

        entry: dict[str, Any] = {
            "station_id": str(st["id"]),
            "station_name": str(st["name"]),
            "network": str(st["network"]),
            "basin_tag": bname,
            "inside_official_adbpo_secchia_polygon": True,
            "catalog_basin_tag_matches_secchia": True,
            "spatial_check_crs": "EPSG:3035",
            "inclusion_criterion": INCLUSION_CRITERION,
            "elevation_m": st.get("height"),
            "native_coords_crs": "EPSG:4326",
            "coords_original_catalog": [float(lon), float(lat)],
            "variable_id": var,
            "nominal_begin": str(item["begin"])[:10],
            "nominal_end": str(item["end"])[:10],
            "nominal_record_count": int(item["count"]),
        }

        if var == "0,0,86400/1,-,-,-/B13226":
            entry["variable_family"] = "DISCHARGE_DAILY"
            entry["expected_unit"] = "M**3/S"
            discharge_rows.append(entry)
        elif (
            var == "1,0,86400/1,-,-,-/B13011"
            and str(item["end"])[:4] >= "2023"
            and str(item["begin"])[:4] <= "2005"
        ):
            entry["variable_family"] = "PRECIPITATION_DAILY"
            entry["expected_unit"] = "KG/M**2"
            if st["network"] == "simnpr":
                rain_simnpr_rows.append(entry)
            elif st["network"] == "idrost":
                rain_idrost_rows.append(entry)
        elif var == "254,0,0/1,-,-,-/B13215":
            entry["variable_family"] = "WATER_LEVEL_NOT_DISCHARGE"
            entry["expected_unit"] = "M"
            entry["convertible_to_discharge_without_rating_curve"] = False
            water_level_rows.append(entry)

    discharge_rows.sort(key=lambda r: (r["station_name"], r["station_id"]))
    rain_simnpr_rows.sort(key=lambda r: (r["station_name"], r["station_id"]))
    rain_idrost_rows.sort(key=lambda r: (r["station_name"], r["station_id"]))
    water_level_rows.sort(key=lambda r: (r["station_name"], r["network"], r["station_id"]))

    doc: dict[str, Any] = {
        "schema_version": "1.1.0",
        "gate_id": "GATE_1_2_LINEA_B2_SECCHIA_DEXT3R_TARGET_CATALOG",
        "generator_script": "scripts/phase1_build_secchia_dext3r_catalog.py",
        "verified_input_sha256": verified_hashes,
        "basin": {
            "name": "Fiume Secchia",
            "district_code": "ITB",
            "official_watershed_manifest": "data/raw/phase1_geometries/adbpo/AdbPo_bacini_12nov13_UTMED50.SHP.manifest.json",
            "official_area_km2": ws_area_km2,
        },
        "source_catalog_manifests": [
            "data/raw/phase1_hydrometeo/secchia_itb/dext3r_stations.json.manifest.json",
            "data/raw/phase1_hydrometeo/secchia_itb/dext3r_variables.json.manifest.json",
            "data/raw/phase1_hydrometeo/secchia_itb/dext3r_archivesummary.json.manifest.json",
        ],
        "four_axis_lifecycle_status": {
            "DATA_ACQUISITION_STATUS": "CATALOG_ONLY",
            "DATA_QUALITY_STATUS": "UNAUDITED",
            "SCIENTIFIC_USE_STATUS": "PROHIBITED",
            "MODEL_APPROVAL_STATUS": "NOT_APPROVED",
        },
        "expected_csv_drop_directory": "data/raw/phase1_hydrometeo/secchia_itb/dext3r",
        "governance_rules": {
            "nominal_catalog_coverage_is_not_actual_daily_coverage": True,
            "allow_level_to_discharge_conversion_without_rating_curve": False,
            "allow_simnpr_idrost_merge_without_overlap_audit": False,
        },
        "counts": {
            "discharge_daily_B13226_idrtl9": len(discharge_rows),
            "precipitation_daily_B13011_simnpr": len(rain_simnpr_rows),
            "precipitation_daily_B13011_idrost": len(rain_idrost_rows),
            "water_level_B13215_reference_only": len(water_level_rows),
        },
        "discharge_daily_B13226": discharge_rows,
        "precipitation_daily_B13011_simnpr": rain_simnpr_rows,
        "precipitation_daily_B13011_idrost": rain_idrost_rows,
        "water_level_B13215_NOT_DISCHARGE": water_level_rows,
    }

    header = (
        "# Catalogo target deterministico delle stazioni ARPAE Dext3r nel bacino ufficiale AdBPo Secchia (ITB)\n"
        "# Generato programmaticamente da scripts/phase1_build_secchia_dext3r_catalog.py a partire da:\n"
        "#   dext3r_stations.json, dext3r_variables.json, dext3r_archivesummary.json, AdBPo_bacini_12nov13_UTMED50.SHP.\n"
        "#\n"
        "# Governance vincolante: inventario di acquisizione (DATA_ACQUISITION_STATUS=CATALOG_ONLY),\n"
        "# NON certificazione delle serie. Le reti simnpr e idrost restano separate; B13215 non e' mai portata.\n\n"
    )
    return header + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build or deterministically verify config/gate12_secchia_dext3r_target_catalog.yaml."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify byte-for-byte determinism against the existing catalog YAML without overwriting.",
    )
    args = parser.parse_args()

    rendered = render_secchia_catalog_yaml()
    if args.check:
        if not OUTPUT_YAML.is_file():
            raise SystemExit(f"FAIL: missing catalog file {OUTPUT_YAML}")
        existing = OUTPUT_YAML.read_text(encoding="utf-8").replace("\r\n", "\n")
        if existing != rendered.replace("\r\n", "\n"):
            raise SystemExit(f"FAIL: {OUTPUT_YAML} differs from deterministic regeneration")
        print(f"OK deterministic check passed: {OUTPUT_YAML} matches byte-for-byte ({len(rendered):,} chars)")
        return

    OUTPUT_YAML.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"Wrote deterministic catalog: {OUTPUT_YAML} ({len(rendered):,} chars)")


if __name__ == "__main__":
    main()
