"""Phase 1.2 reproducible acquisition & feasibility inspection for Secchia (ITB) and Sele (ITF).

Separately analyzes precipitation and river discharge/hydrometry networks,
records SHA-256 provenance manifests in data/raw/phase1_hydrometeo/, and produces
outputs/phase1_hydrometeo_inspection.json without any silent fallbacks.
"""

from __future__ import annotations

import json
import re
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from water_risk.acquisition.downloader import download_official_dataset
from water_risk.contracts import EpistemicClass, MissingDataError

RAW_HYDRO_DIR = REPO_ROOT / "data" / "raw" / "phase1_hydrometeo"
RAW_GEO_DIR = REPO_ROOT / "data" / "raw" / "phase1_geometries"
OUT_JSON = REPO_ROOT / "outputs" / "phase1_hydrometeo_inspection.json"

SPECS = [
    {
        "dataset_id": "arpae_allerta_rain_stations_snapshot",
        "source_id": "HAZ_METEO_SCIA_ARPA",
        "epistemic_class": EpistemicClass.DIRECT_OBSERVATION,
        "url": "https://allertameteo.regione.emilia-romagna.it/o/api/allerta/get-sensor-values-no-time?variabile=1,0,3600/1,-,-,-/B13011",
        "rel_dest": "secchia_itb/arpae_allerta_rain_stations.json",
        "reference_period": "2026-12-07_snapshot",
        "license_name": "CC-BY-4.0",
        "version": "AllertaMeteoER_B13011_snapshot",
    },
    {
        "dataset_id": "arpae_allerta_hydro_stations_snapshot",
        "source_id": "HAZ_HYDRO_ARPA_ISPRA",
        "epistemic_class": EpistemicClass.DIRECT_OBSERVATION,
        "url": "https://allertameteo.regione.emilia-romagna.it/o/api/allerta/get-sensor-values-no-time?variabile=254,0,0/1,-,-,-/B13215",
        "rel_dest": "secchia_itb/arpae_allerta_hydro_stations.json",
        "reference_period": "2026-12-07_snapshot",
        "license_name": "CC-BY-4.0",
        "version": "AllertaMeteoER_B13215_snapshot",
    },
    {
        "dataset_id": "arpae_ods_portata_istantanea_recenti",
        "source_id": "HAZ_HYDRO_ARPA_ISPRA",
        "epistemic_class": EpistemicClass.DIRECT_OBSERVATION,
        "url": "https://dati.arpae.it/api/explore/v2.1/catalog/datasets/meteo-dati-osservati-portata-istantanea-recenti/exports/json",
        "rel_dest": "secchia_itb/arpae_portata_istantanea_recenti.json",
        "reference_period": "recent_operational_window",
        "license_name": "CC-BY-4.0",
        "version": "ARPAE_ODS_discharge_recent",
    },
    {
        "dataset_id": "arpae_erg5v2_cell_00637_daily_2001_2025",
        "source_id": "HAZ_METEO_SCIA_ARPA",
        "epistemic_class": EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        "url": "https://dati-simc.arpae.it/opendata/erg5v2/timeseries/00637/00637_2001-2025_d.csv",
        "rel_dest": "secchia_itb/erg5v2_cell_00637_daily.csv",
        "reference_period": "2001-2025",
        "license_name": "CC-BY-4.0",
        "version": "ARPAE_ERG5v2_daily",
    },
    {
        "dataset_id": "campania_cf_stazioni_registry",
        "source_id": "HAZ_METEO_SCIA_ARPA",
        "epistemic_class": EpistemicClass.DIRECT_OBSERVATION,
        "url": "https://centrofunzionale.regione.campania.it/CentroFunzionalePortaleRest/rest/recuperodati/stazioniByFilters",
        "rel_dest": "sele_itf/campania_cf_stazioni.json",
        "reference_period": "2026-12-07_registry",
        "license_name": "open_institutional_regione_campania",
        "version": "CampaniaCF_stazioni_registry",
    },
    {
        "dataset_id": "campania_cf_sensori_registry",
        "source_id": "HAZ_HYDRO_ARPA_ISPRA",
        "epistemic_class": EpistemicClass.DIRECT_OBSERVATION,
        "url": "https://centrofunzionale.regione.campania.it/CentroFunzionalePortaleRest/rest/recuperodati/sensoriByFilters",
        "rel_dest": "sele_itf/campania_cf_sensori.json",
        "reference_period": "2026-12-07_registry",
        "license_name": "open_institutional_regione_campania",
        "version": "CampaniaCF_sensori_registry",
    },
]


def load_known_sources() -> set[str]:
    cfg = yaml.safe_load((REPO_ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))
    return set(cfg["sources"].keys())


def probe_arpae_erg5_and_opendata() -> dict:
    """Check ERG5v2 2001-present daily precipitation CSV availability on dati-simc.arpae.it."""
    ctx = ssl.create_default_context()
    out: dict = {}
    for key, url in (
        ("erg5_timeseries_dir", "https://dati-simc.arpae.it/opendata/erg5v2/timeseries/"),
        ("simc_opendata_root", "https://dati-simc.arpae.it/opendata/"),
        ("erg5_sample_cell_01000", "https://dati-simc.arpae.it/opendata/erg5v2/timeseries/01000/01000_2001-2025_d.csv"),
    ):
        req = urllib.request.Request(url, headers={"User-Agent": "water-risk-v2-phase1/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:
                txt = resp.read(200_000).decode("utf-8", errors="replace")
                links = sorted(set(re.findall(r'href=["\']([^"\']+)["\']', txt)))
                out[key] = {"ok": True, "status": resp.status, "links_sample": links[:25], "snippet": txt[:300]}
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as err:
            out[key] = {"ok": False, "error": f"{type(err).__name__}: {err}"}
    return out


def download_all() -> dict:
    known = load_known_sources()
    results: dict = {"files": {}, "errors": {}, "erg5_probe": {}}
    for spec in SPECS:
        dest = RAW_HYDRO_DIR / spec["rel_dest"]
        try:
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
                timeout_s=60,
            )
            results["files"][spec["dataset_id"]] = {
                "path": str(data_path.relative_to(REPO_ROOT)),
                "manifest": str(manifest_path.relative_to(REPO_ROOT)),
                "size_bytes": data_path.stat().st_size,
                "sha256": prov.sha256,
                "url": prov.url,
            }
            print(f"OK {spec['dataset_id']} ({data_path.stat().st_size:,} B) sha256={prov.sha256[:12]}...")
        except MissingDataError as err:
            results["errors"][spec["dataset_id"]] = str(err)
            print(f"MISSING {spec['dataset_id']}: {err}")

    results["erg5_probe"] = probe_arpae_erg5_and_opendata()
    for k, v in results["erg5_probe"].items():
        print(f"[ERG5 probe {k}] ok={v.get('ok')} err={v.get('error')} links={len(v.get('links_sample', []))}")

    # Persist download summary for sandboxed inspection
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    return results


def inspect_all() -> dict:
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    summary = json.loads(OUT_JSON.read_text(encoding="utf-8")) if OUT_JSON.is_file() else {}

    # Load official Secchia polygon (AdBPo)
    adbpo = gpd.read_file(RAW_GEO_DIR / "adbpo/AdbPo_bacini_12nov13_UTMED50.SHP")
    secchia_poly = adbpo[adbpo["NOMEBAC"].astype(str).str.contains("SECCHIA", case=False, na=False)].to_crs("EPSG:3035")
    secchia_geom = secchia_poly.geometry.union_all()

    # 1. Inspect ARPAE rain & hydro stations inside Secchia
    secchia_report: dict = {}
    for label, fname in (
        ("precipitation_allertameteo", "secchia_itb/arpae_allerta_rain_stations.json"),
        ("hydrometry_allertameteo", "secchia_itb/arpae_allerta_hydro_stations.json"),
    ):
        p = RAW_HYDRO_DIR / fname
        if not p.is_file():
            secchia_report[label] = {"available": False}
            continue
        raw = json.loads(p.read_text(encoding="utf-8"))
        # AllertaMeteoER JSON is a list where index 0 is metadata/legend and 1..N are station dicts
        rows = []
        items = raw if isinstance(raw, list) else [raw]
        for item in items:
            if not isinstance(item, dict):
                continue
            lat = item.get("lat")
            lon = item.get("lon")
            if lat is None or lon is None:
                continue
            lat_f = float(lat) / 1e5 if abs(float(lat)) > 100 else float(lat)
            lon_f = float(lon) / 1e5 if abs(float(lon)) > 100 else float(lon)
            rows.append({
                "id": item.get("idstazione") or item.get("ident") or item.get("id"),
                "name": item.get("nomestaz") or item.get("name"),
                "basin": item.get("bacino"),
                "subbasin": item.get("sottobacino"),
                "lon": lon_f,
                "lat": lat_f,
                "geometry": Point(lon_f, lat_f),
            })
        if rows:
            st_gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326").to_crs("EPSG:3035")
            inside = st_gdf[st_gdf.geometry.within(secchia_geom)]
            secchia_report[label] = {
                "total_regional_stations": len(st_gdf),
                "stations_inside_secchia_polygon": len(inside),
                "sample_secchia_stations": inside[["id", "name", "basin", "lon", "lat"]].head(20).to_dict(orient="records"),
            }
            print(f"[Secchia {label}] regional={len(st_gdf)} inside_secchia={len(inside)}")

    # 2. Inspect ARPAE ODS discharge recent dataset inside Secchia
    q_path = RAW_HYDRO_DIR / "secchia_itb/arpae_portata_istantanea_recenti.json"
    if q_path.is_file():
        q_raw = json.loads(q_path.read_text(encoding="utf-8"))
        q_df = pd.DataFrame(q_raw)
        if not q_df.empty and {"lon", "lat", "date"}.issubset(q_df.columns):
            q_df["lon_f"] = q_df["lon"].astype(float) / 1e5
            q_df["lat_f"] = q_df["lat"].astype(float) / 1e5
            q_df["dt"] = pd.to_datetime(q_df["date"], errors="coerce", utc=True)
            uniq_st = q_df.groupby(["lon_f", "lat_f"], as_index=False).agg(
                n_obs=("date", "count"),
                min_date=("dt", "min"),
                max_date=("dt", "max"),
            )
            st_gdf = gpd.GeoDataFrame(
                uniq_st,
                geometry=[Point(x, y) for x, y in zip(uniq_st["lon_f"], uniq_st["lat_f"])],
                crs="EPSG:4326",
            ).to_crs("EPSG:3035")
            inside_q = st_gdf[st_gdf.geometry.within(secchia_geom)]
            secchia_report["discharge_ods_recent"] = {
                "total_records": len(q_df),
                "total_regional_discharge_stations": len(st_gdf),
                "discharge_stations_inside_secchia": len(inside_q),
                "global_min_date": str(q_df["dt"].min()),
                "global_max_date": str(q_df["dt"].max()),
                "secchia_discharge_stations": [
                    {
                        "lon": round(float(r["lon_f"]), 5),
                        "lat": round(float(r["lat_f"]), 5),
                        "n_obs": int(r["n_obs"]),
                        "min_date": str(r["min_date"]),
                        "max_date": str(r["max_date"]),
                    }
                    for _, r in inside_q.iterrows()
                ],
            }
            print(
                f"[Secchia discharge ODS] regional_stations={len(st_gdf)} "
                f"inside_secchia={len(inside_q)} window={q_df['dt'].min()}..{q_df['dt'].max()}"
            )

    summary["secchia_itb_analysis"] = secchia_report

    # 3. Inspect Campania Centro Funzionale stations & sensors for Sele (ITF)
    sele_report: dict = {}
    camp_st_path = RAW_HYDRO_DIR / "sele_itf/campania_cf_stazioni.json"
    camp_sn_path = RAW_HYDRO_DIR / "sele_itf/campania_cf_sensori.json"
    sele_basin_keywords = (
        "sele",
        "tanagro",
        "calore lucano",
        "platano",
        "fiumara di muro",
        "fasanella",
    )
    sele_station_ids: set[str] = set()
    if camp_st_path.is_file():
        st_raw = json.loads(camp_st_path.read_text(encoding="utf-8"))
        st_list = (
            st_raw
            if isinstance(st_raw, list)
            else st_raw.get("listaStazioni", st_raw.get("stazioni", st_raw.get("data", [])))
        )
        sample_keys = list(st_list[0].keys()) if st_list and isinstance(st_list[0], dict) else []
        sele_direct = []
        sele_tributaries = []
        for s in st_list:
            if not isinstance(s, dict):
                continue
            bac = str(s.get("bacino") or "").strip().lower()
            if bac == "sele":
                sele_direct.append(s)
                sele_station_ids.add(str(s.get("idStazione")))
            elif any(k in bac for k in sele_basin_keywords):
                sele_tributaries.append(s)
                sele_station_ids.add(str(s.get("idStazione")))
        sele_regions = sorted({str(s.get("regione")) for s in sele_direct + sele_tributaries if s.get("regione")})
        sele_report["stations_registry"] = {
            "total_campania_network_stations": len(st_list),
            "sample_keys": sample_keys,
            "sele_main_basin_stations": len(sele_direct),
            "sele_tributary_stations": len(sele_tributaries),
            "sele_total_watershed_stations": len(sele_station_ids),
            "regions_covered_by_sele_stations": sele_regions,
            "sele_direct_sample": [
                {
                    "id": s.get("idStazione"),
                    "name": s.get("denominazione"),
                    "comune": s.get("comune"),
                    "provincia": s.get("provincia"),
                    "regione": s.get("regione"),
                    "quota_m": s.get("quota"),
                    "bacino": s.get("bacino"),
                }
                for s in sele_direct
            ],
            "sele_tributaries_sample": [
                {
                    "id": s.get("idStazione"),
                    "name": s.get("denominazione"),
                    "regione": s.get("regione"),
                    "quota_m": s.get("quota"),
                    "bacino": s.get("bacino"),
                }
                for s in sele_tributaries[:15]
            ],
        }
        print(
            f"[Campania CF stations] total={len(st_list)} sele_main={len(sele_direct)} "
            f"sele_tributaries={len(sele_tributaries)} regions={sele_regions}"
        )

    if camp_sn_path.is_file():
        sn_raw = json.loads(camp_sn_path.read_text(encoding="utf-8"))
        sn_list = (
            sn_raw
            if isinstance(sn_raw, list)
            else sn_raw.get("listaSensori", sn_raw.get("sensori", sn_raw.get("data", [])))
        )
        sample_keys = list(sn_list[0].keys()) if sn_list and isinstance(sn_list[0], dict) else []
        sele_sensors = [
            s for s in sn_list
            if isinstance(s, dict) and str(s.get("idStazione") or s.get("idstazione") or "") in sele_station_ids
        ]
        if not sele_sensors:
            sele_sensors = [
                s for s in sn_list
                if isinstance(s, dict) and any(k in json.dumps(s, ensure_ascii=False).lower() for k in sele_basin_keywords)
            ]
        type_counts: dict[str, int] = {}
        sele_type_counts: dict[str, int] = {}
        for s in sn_list:
            if not isinstance(s, dict):
                continue
            t = str(
                s.get("tipoSensore")
                or s.get("descrizioneTipoSensore")
                or s.get("descrTipoSensore")
                or s.get("tipo")
                or "unknown"
            )
            type_counts[t] = type_counts.get(t, 0) + 1
        for s in sele_sensors:
            t = str(
                s.get("tipoSensore")
                or s.get("descrizioneTipoSensore")
                or s.get("descrTipoSensore")
                or s.get("tipo")
                or "unknown"
            )
            sele_type_counts[t] = sele_type_counts.get(t, 0) + 1
        sele_report["sensors_registry"] = {
            "total_campania_sensors": len(sn_list),
            "sample_keys": sample_keys,
            "global_sensor_types": type_counts,
            "sele_sensors_count": len(sele_sensors),
            "sele_sensor_types": sele_type_counts,
            "sele_sensors_sample": sele_sensors[:10],
        }
        print(f"[Campania CF sensors] total={len(sn_list)} sele_sensors={len(sele_sensors)} sele_types={sele_type_counts}")

    # 4. Inspect downloaded ERG5v2 daily precipitation CSV if present
    erg5_csv = RAW_HYDRO_DIR / "secchia_itb/erg5v2_cell_00637_daily.csv"
    if erg5_csv.is_file():
        df_e = pd.read_csv(erg5_csv)
        date_col = df_e.columns[0]
        dt = pd.to_datetime(df_e[date_col], errors="coerce")
        precip_col = next((c for c in df_e.columns if "prec" in c.lower() or "pr" == c.lower()), None)
        missing_pct = float(df_e[precip_col].isna().mean() * 100.0) if precip_col else None
        summary["secchia_itb_analysis"]["erg5v2_daily_sample"] = {
            "rows": len(df_e),
            "columns": list(df_e.columns),
            "min_date": str(dt.min()),
            "max_date": str(dt.max()),
            "duration_years": round(float((dt.max() - dt.min()).days / 365.25), 2) if pd.notna(dt.min()) else 0.0,
            "precip_col": precip_col,
            "precip_missing_pct": round(missing_pct, 3) if missing_pct is not None else None,
        }
        print(f"[ERG5v2 daily] rows={len(df_e)} span={dt.min()}..{dt.max()} precip_missing_pct={missing_pct}")

    summary["sele_itf_analysis"] = sele_report

    OUT_JSON.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved Phase 1.2 inspection to {OUT_JSON}")
    return summary


def main() -> int:
    download_only = "--download-only" in sys.argv
    inspect_only = "--inspect-only" in sys.argv
    if not inspect_only:
        download_all()
    if not download_only:
        inspect_all()
    return 0


if __name__ == "__main__":
    sys.exit(main())
