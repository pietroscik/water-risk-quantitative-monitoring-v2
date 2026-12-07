"""Phase 1.2 Secchia (ITB) ARPAE Dext3r archive catalog acquisition and availability audit.

Separates precipitation, river discharge (portata, m3/s), and hydrometric level (m)
strictly, without ever conflating level gauges with validated discharge series.

Usage:
    python scripts/phase1_audit_secchia_dext3r_catalog.py --download-only
    python scripts/phase1_audit_secchia_dext3r_catalog.py --inspect-only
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

from water_risk.acquisition.downloader import download_official_dataset
from water_risk.contracts import EpistemicClass, verify_dataset_bundle

SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
RAW_DIR = REPO_ROOT / "data" / "raw" / "phase1_hydrometeo" / "secchia_itb"
ADBPO_BASINS_SHP = (
    REPO_ROOT
    / "data"
    / "raw"
    / "phase1_geometries"
    / "adbpo"
    / "AdbPo_bacini_12nov13_UTMED50.SHP"
)
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_secchia_dext3r_catalog_audit.json"

DEXT3R_ENDPOINTS = [
    (
        "dext3r_stations.json",
        "arpae_dext3r_stations_catalog",
        "HAZ_METEO_SCIA_ARPA",
        "https://simc.arpae.it/meteozen/rt_data/stations",
        "2000-2026",
    ),
    (
        "dext3r_variables.json",
        "arpae_dext3r_variables_catalog",
        "HAZ_METEO_SCIA_ARPA",
        "https://simc.arpae.it/meteozen/rt_data/variables",
        "2026",
    ),
    (
        "dext3r_archivesummary.json",
        "arpae_dext3r_archivesummary_catalog",
        "HAZ_HYDRO_ARPA_ISPRA",
        "https://simc.arpae.it/meteozen/rt_data/archivesummary",
        "1950-2026",
    ),
]

PRIORITY_DISCHARGE_KEYWORDS = ("bacchello", "ponte alto", "veggia", "lugo")


def _load_known_sources() -> set[str]:
    cfg = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))
    return set(cfg["sources"].keys())


def run_downloads() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    known_sources = _load_known_sources()
    for fname, ds_id, source_id, url, ref_period in DEXT3R_ENDPOINTS:
        dest = RAW_DIR / fname
        out_path, _, prov = download_official_dataset(
            url=url,
            dest_path=dest,
            dataset_id=ds_id,
            source_id=source_id,
            epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
            reference_period=ref_period,
            license_name="CC-BY-4.0_ARPAE_Emilia_Romagna",
            version="2026-12-07",
            known_sources=known_sources,
            timeout_s=90,
        )
        print(f"[OK] {out_path.name}: {out_path.stat().st_size:,} B | sha256={prov.sha256[:16]}...")


def _classify_variable(var_obj: dict[str, Any]) -> str:
    desc = str(var_obj.get("description_it", "")).lower()
    cats = " ".join(str(c).lower() for c in (var_obj.get("categories") or []))
    unit = str(var_obj.get("unit", "")).lower()
    bcode = str(var_obj.get("bcode", "")).upper()
    if "portata" in desc or "portata" in cats or "m**3/s" in unit or "m3/s" in unit:
        return "DISCHARGE_PORTATA"
    if "livello" in desc or "idrometr" in desc or "idrometr" in cats or bcode == "B13215":
        return "HYDROMETRIC_LEVEL_ONLY"
    if "precipitaz" in desc or "precipitaz" in cats or bcode == "B13011":
        return "PRECIPITATION"
    return "OTHER"


def run_inspection() -> dict[str, Any]:
    import geopandas as gpd
    from shapely.geometry import Point
    from shapely.prepared import prep

    known_sources = _load_known_sources()
    manifests_verified: list[dict[str, Any]] = []
    for fname, _, _, _, _ in DEXT3R_ENDPOINTS:
        p = RAW_DIR / fname
        prov = verify_dataset_bundle(p, known_sources=known_sources, stage="raw")
        manifests_verified.append(
            {
                "file": p.name,
                "dataset_id": prov.dataset_id,
                "source_id": prov.source_id,
                "bytes": p.stat().st_size,
                "sha256": prov.sha256,
            }
        )
    verify_dataset_bundle(ADBPO_BASINS_SHP, known_sources=known_sources, stage="raw")

    # Load Secchia official AdBPo polygon (CODBAC = 001086) in EPSG:4326
    basins_gdf = gpd.read_file(ADBPO_BASINS_SHP)
    sec_mask = basins_gdf.apply(
        lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1
    )
    sec_4326 = basins_gdf[sec_mask].to_crs("EPSG:4326").geometry.union_all()
    sec_exact = prep(sec_4326)
    sec_buf = prep(sec_4326.buffer(0.005))

    stations = json.loads((RAW_DIR / "dext3r_stations.json").read_text(encoding="utf-8"))
    variables = json.loads((RAW_DIR / "dext3r_variables.json").read_text(encoding="utf-8"))
    summary = json.loads((RAW_DIR / "dext3r_archivesummary.json").read_text(encoding="utf-8"))

    # Also load AllertaMeteo active rain snapshot (23 stations inside exact polygon) for explicit reconciliation
    allerta_rain_path = RAW_DIR / "arpae_allerta_rain_stations.json"
    verify_dataset_bundle(allerta_rain_path, known_sources=known_sources, stage="raw")
    allerta_raw = json.loads(allerta_rain_path.read_text(encoding="utf-8"))
    allerta_exact_23: list[dict[str, Any]] = []
    for item in allerta_raw:
        if not isinstance(item, dict) or "lat" not in item or "lon" not in item:
            continue
        try:
            lat = float(item["lat"]) / 1e5 if abs(float(item["lat"])) > 90 else float(item["lat"])
            lon = float(item["lon"]) / 1e5 if abs(float(item["lon"])) > 180 else float(item["lon"])
        except (TypeError, ValueError):
            continue
        if sec_exact.contains(Point(lon, lat)):
            allerta_exact_23.append(
                {
                    "id": str(item.get("idstazione") or item.get("id") or ""),
                    "name": str(item.get("nomestaz") or item.get("name") or "").strip(),
                    "lon": round(lon, 5),
                    "lat": round(lat, 5),
                }
            )

    var_by_id = {v["id"]: v for v in variables}
    var_classes = {v["id"]: _classify_variable(v) for v in variables}

    # Inventory all discharge, level, and precipitation variable definitions in Dext3r
    catalog_vars_by_class: dict[str, list[dict[str, Any]]] = {
        "PRECIPITATION": [],
        "DISCHARGE_PORTATA": [],
        "HYDROMETRIC_LEVEL_ONLY": [],
    }
    for v in variables:
        cls = var_classes[v["id"]]
        if cls in catalog_vars_by_class:
            catalog_vars_by_class[cls].append(
                {
                    "id": v["id"],
                    "bcode": v.get("bcode"),
                    "unit": v.get("unit"),
                    "description_it": v.get("description_it"),
                }
            )

    # Filter Dext3r stations, strictly separating exact AdBPo polygon vs 500m buffer vs plain-border tags
    sec_stations: dict[str, dict[str, Any]] = {}
    for s in stations:
        geom = s.get("geometry") or {}
        coords = geom.get("coordinates")
        basin_name = str((s.get("basin") or {}).get("name") or "").lower()
        inside_exact = False
        inside_buf = False
        if isinstance(coords, list) and len(coords) >= 2:
            pt = Point(float(coords[0]), float(coords[1]))
            inside_exact = bool(sec_exact.contains(pt))
            inside_buf = bool(sec_buf.contains(pt))
        if inside_exact or inside_buf or "secchia" in basin_name:
            if inside_exact:
                spatial_class = "inside_exact_adbpo_polygon"
            elif inside_buf:
                spatial_class = "in_500m_divide_buffer_only"
            else:
                spatial_class = "outside_polygon_plain_tag_only"
            sec_stations[s["id"]] = {
                "id": s["id"],
                "name": s.get("name"),
                "network": s.get("network"),
                "height_m": s.get("height"),
                "coordinates": coords,
                "municipality": (s.get("municipality") or {}).get("name"),
                "province": (s.get("province") or {}).get("name"),
                "basin_tag": (s.get("basin") or {}).get("name"),
                "inside_exact_adbpo_polygon": inside_exact,
                "inside_adbpo_buffer_500m": inside_buf,
                "spatial_membership_class": spatial_class,
                "owner": (s.get("owner") or {}).get("name"),
                "manager": (s.get("manager") or {}).get("name"),
            }

    # Join archive summary entries for Secchia stations
    rain_records: list[dict[str, Any]] = []
    discharge_records: list[dict[str, Any]] = []
    level_records: list[dict[str, Any]] = []

    for row in summary:
        sid = row.get("station")
        if sid not in sec_stations:
            continue
        vid = row.get("variable")
        cls = var_classes.get(vid, "OTHER")
        if cls == "OTHER":
            continue
        begin = str(row.get("begin") or "")
        end = str(row.get("end") or "")
        begin_yr = int(begin[:4]) if len(begin) >= 4 and begin[:4].isdigit() else None
        end_yr = int(end[:4]) if len(end) >= 4 and end[:4].isdigit() else None
        covers_2004_2025 = (
            begin_yr is not None and end_yr is not None and begin_yr <= 2004 and end_yr >= 2025
        )
        covers_2000_2025 = (
            begin_yr is not None and end_yr is not None and begin_yr <= 2000 and end_yr >= 2025
        )
        rec = {
            **sec_stations[sid],
            "variable_id": vid,
            "variable_desc": var_by_id[vid].get("description_it"),
            "unit": var_by_id[vid].get("unit"),
            "begin": begin,
            "end": end,
            "count": row.get("count"),
            "covers_2004_2025_nominal": covers_2004_2025,
            "covers_2000_2025_nominal": covers_2000_2025,
        }
        if cls == "PRECIPITATION":
            rain_records.append(rec)
        elif cls == "DISCHARGE_PORTATA":
            discharge_records.append(rec)
        elif cls == "HYDROMETRIC_LEVEL_ONLY":
            level_records.append(rec)

    # Highlight priority discharge stations (Ponte Bacchello, Ponte Alto, Ponte Veggia, Lugo)
    priority_audit: list[dict[str, Any]] = []
    for kw in PRIORITY_DISCHARGE_KEYWORDS:
        matched_st = [s for s in sec_stations.values() if kw in str(s.get("name") or "").lower()]
        matched_q = [r for r in discharge_records if kw in str(r.get("name") or "").lower()]
        matched_h = [r for r in level_records if kw in str(r.get("name") or "").lower()]
        priority_audit.append(
            {
                "priority_station_keyword": kw,
                "matched_stations_in_dext3r": [
                    {"id": s["id"], "name": s["name"], "network": s["network"]} for s in matched_st
                ],
                "discharge_series_available": [
                    {
                        "station_id": r["id"],
                        "name": r["name"],
                        "variable_id": r["variable_id"],
                        "desc": r["variable_desc"],
                        "unit": r["unit"],
                        "begin": r["begin"],
                        "end": r["end"],
                        "count": r["count"],
                        "covers_2004_2025_nominal": r["covers_2004_2025_nominal"],
                    }
                    for r in matched_q
                ],
                "hydrometric_level_only_series": [
                    {
                        "station_id": r["id"],
                        "name": r["name"],
                        "variable_id": r["variable_id"],
                        "desc": r["variable_desc"],
                        "begin": r["begin"],
                        "end": r["end"],
                        "count": r["count"],
                        "covers_2004_2025_nominal": r["covers_2004_2025_nominal"],
                    }
                    for r in matched_h
                ],
            }
        )

    # Deduplicate rain stations covering 2004-2025 nominally, separated by exact polygon vs buffer/plain
    rain_2004_exact: dict[str, dict[str, Any]] = {}
    rain_2004_buffer_or_plain: dict[str, dict[str, Any]] = {}
    rain_any_by_norm_name: dict[str, dict[str, Any]] = {}
    for r in rain_records:
        nk = str(r.get("name") or "").strip().lower()
        prev_any = rain_any_by_norm_name.get(nk)
        if prev_any is None or str(r["begin"]) < str(prev_any["begin"]):
            rain_any_by_norm_name[nk] = r
        if r["covers_2004_2025_nominal"]:
            target_map = (
                rain_2004_exact if r["inside_exact_adbpo_polygon"] else rain_2004_buffer_or_plain
            )
            cur = target_map.get(r["id"])
            if cur is None or (r["count"] or 0) > (cur["count"] or 0):
                target_map[r["id"]] = r

    # Reconcile the 23 AllertaMeteo active gauges against Dext3r exact-polygon 2004-2025 & buffer/plain
    allerta_by_name = {s["name"].lower(): s for s in allerta_exact_23}
    dx_exact_by_name = {str(s["name"]).strip().lower(): s for s in rain_2004_exact.values()}
    reconciliation_23_vs_25 = {
        "allertameteo_active_inside_exact_polygon_count": len(allerta_exact_23),
        "dext3r_2004_2025_inside_exact_polygon_count": len(rain_2004_exact),
        "dext3r_2004_2025_buffer_or_plain_tag_only_count": len(rain_2004_buffer_or_plain),
        "dext3r_2004_2025_combined_previous_unfiltered_count": len(rain_2004_exact)
        + len(rain_2004_buffer_or_plain),
        "in_both_allertameteo_and_dext3r_exact_2004_2025": sorted(
            allerta_by_name[k]["name"] for k in (set(allerta_by_name) & set(dx_exact_by_name))
        ),
        "in_allertameteo_23_but_not_dext3r_2004_2025": [
            {
                "name": allerta_by_name[k]["name"],
                "dext3r_earliest_rain_begin": rain_any_by_norm_name[k]["begin"]
                if k in rain_any_by_norm_name
                else "NOT_FOUND_IN_DEXT3R_BY_NAME",
                "dext3r_latest_rain_end": rain_any_by_norm_name[k]["end"]
                if k in rain_any_by_norm_name
                else None,
            }
            for k in sorted(set(allerta_by_name) - set(dx_exact_by_name))
        ],
        "in_dext3r_exact_2004_2025_but_not_allertameteo_23": [
            {
                "name": dx_exact_by_name[k]["name"],
                "network": dx_exact_by_name[k]["network"],
                "begin": dx_exact_by_name[k]["begin"],
                "end": dx_exact_by_name[k]["end"],
            }
            for k in sorted(set(dx_exact_by_name) - set(allerta_by_name))
        ],
        "outside_exact_polygon_buffer_or_plain_only": [
            {
                "name": r["name"],
                "network": r["network"],
                "basin_tag": r["basin_tag"],
                "spatial_membership_class": r["spatial_membership_class"],
                "begin": r["begin"],
            }
            for r in sorted(rain_2004_buffer_or_plain.values(), key=lambda x: str(x["name"]))
        ],
    }

    rain_2004_stations = {**rain_2004_exact, **rain_2004_buffer_or_plain}

    discharge_2004_stations = {}
    for r in discharge_records:
        if r["covers_2004_2025_nominal"]:
            cur = discharge_2004_stations.get(r["id"])
            if cur is None or (r["count"] or 0) > (cur["count"] or 0):
                discharge_2004_stations[r["id"]] = r

    result = {
        "basin": "Secchia (ITB, CODBAC 001086)",
        "dext3r_access_constraint": (
            "Dext3r archive metadata endpoints (/stations, /variables, /archivesummary) are open JSON, "
            "while CSV time-series extraction (debra/api/data) requires submitting a user email address "
            "to receive the async download link. Continuity, missing %, and rating-curve validity can "
            "only be computed after the raw CSVs are received and manifested."
        ),
        "verified_manifests": manifests_verified,
        "dext3r_variable_definitions": catalog_vars_by_class,
        "secchia_stations_total_in_dext3r": len(sec_stations),
        "precipitation_summary": {
            "total_series_entries": len(rain_records),
            "unique_stations_with_any_rain": len({r["id"] for r in rain_records}),
            "unique_stations_covering_2004_2025_inside_exact_polygon": len(rain_2004_exact),
            "unique_stations_covering_2004_2025_buffer_or_plain_only": len(
                rain_2004_buffer_or_plain
            ),
            "unique_stations_covering_2004_2025_nominal": len(rain_2004_stations),
            "unique_stations_covering_2000_2025_nominal": len(
                {r["id"] for r in rain_records if r["covers_2000_2025_nominal"]}
            ),
            "reconciliation_allertameteo_23_vs_dext3r_25": reconciliation_23_vs_25,
            "stations_2004_2025_inside_exact_polygon": sorted(
                rain_2004_exact.values(), key=lambda x: str(x.get("name"))
            ),
            "stations_2004_2025_nominal": sorted(
                rain_2004_stations.values(), key=lambda x: str(x.get("name"))
            ),
        },
        "discharge_portata_summary": {
            "total_discharge_series_entries": len(discharge_records),
            "unique_stations_with_discharge": len({r["id"] for r in discharge_records}),
            "unique_stations_covering_2004_2025_nominal": len(discharge_2004_stations),
            "all_discharge_series": sorted(
                discharge_records, key=lambda x: (str(x.get("name")), str(x.get("begin")))
            ),
        },
        "hydrometric_level_only_summary": {
            "total_level_series_entries": len(level_records),
            "unique_stations_with_level_only": len({r["id"] for r in level_records}),
            "unique_stations_covering_2004_2025_nominal": len(
                {r["id"] for r in level_records if r["covers_2004_2025_nominal"]}
            ),
            "governance_note": (
                "Hydrometric level (m) is strictly separated from river discharge (m3/s) and MUST NOT "
                "be substituted for validated discharge without a documented, time-valid rating curve."
            ),
        },
        "priority_discharge_stations_audit": priority_audit,
    }

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote Secchia Dext3r catalog audit to {OUTPUT_JSON}")
    print(
        f"Secchia Dext3r stations={len(sec_stations)} | "
        f"Rain(2004-2025 nominal)={len(rain_2004_stations)} | "
        f"Discharge(Portata any)={len({r['id'] for r in discharge_records})} "
        f"(2004-2025 nominal={len(discharge_2004_stations)}) | "
        f"Level-only(2004-2025 nominal)={len({r['id'] for r in level_records if r['covers_2004_2025_nominal']})}"
    )
    for pa in priority_audit:
        print(
            f"  Priority '{pa['priority_station_keyword']}': "
            f"discharge_series={len(pa['discharge_series_available'])}, "
            f"level_only_series={len(pa['hydrometric_level_only_series'])}"
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 1.2 Secchia Dext3r catalog audit.")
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
