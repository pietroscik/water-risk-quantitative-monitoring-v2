"""Phase 1.3 independent acquisition and empirical audit across the 99 pilot municipalities:
56 Secchia (ITB) + 43 Ombrone Grossetano (ITC).

Sources covered:
- ISPRA IdroGEO municipal indicators API (hydraulic P3/P2/P1 vs landslide P4..P1/AA)
- ISTAT SDMX 22_289 (Popolazione residente comunale, 2021-2025)
- ISTAT SDMX 183_285 (ASIA Unita' locali e addetti comunali, 2021-2024)
- Agenzia delle Entrate Statistiche Catastali 2025 (Tabelle2025.zip — administrative stock ONLY)

Usage:
    python scripts/phase1_acquire_gate13.py --download-only
    python scripts/phase1_acquire_gate13.py --inspect-only
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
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
    decompose_cumulative_flood_to_mutually_exclusive_shares,
    inspect_missing_values,
    validate_cumulative_flood_hazard_hierarchy,
    validate_mutually_exclusive_landslide_areas,
    verify_dataset_bundle,
)

SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
RAW_DIR = REPO_ROOT / "data" / "raw" / "phase1_gate13"
ISTAT_ZIP = REPO_ROOT / "data" / "raw" / "phase1_geometries" / "istat" / "Limiti01012025_g.zip"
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
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_gate13_inspection.json"

IDROGEO_COMUNI_URL = "https://idrogeo.isprambiente.it/api/pir/comuni"
ADE_CATASTO_2025_URL = "https://www.agenziaentrate.gov.it/portale/documents/d/guest/tabelle2025"


def _load_known_sources() -> set[str]:
    cfg = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))
    return set(cfg["sources"].keys())


def _compute_99_pilot_municipalities() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute exact LAU x watershed intersections for Secchia (ITB) and Ombrone (ITC) in EPSG:3035."""
    import geopandas as gpd
    from pyproj import Transformer
    from shapely.geometry import shape
    from shapely.ops import transform

    with zipfile.ZipFile(ISTAT_ZIP) as zf:
        com_shp = next(
            n for n in zf.namelist() if n.lower().endswith(".shp") and "com" in n.lower()
        )
    comuni_3035 = gpd.read_file(f"zip://{ISTAT_ZIP}!{com_shp}").to_crs("EPSG:3035")
    comuni_3035["geometry"] = comuni_3035.geometry.buffer(0)
    com_area_km2 = {
        str(row["PRO_COM_T"]).zfill(6): float(row.geometry.area / 1e6)
        for _, row in comuni_3035.iterrows()
    }

    def _intersect_basin(geom_3035: Any, basin_label: str) -> list[dict[str, Any]]:
        bgdf = gpd.GeoDataFrame([{"basin": basin_label, "geometry": geom_3035}], crs="EPSG:3035")
        inter = gpd.overlay(comuni_3035, bgdf, how="intersection")
        inter["inter_km2"] = inter.geometry.area / 1e6
        rows: list[dict[str, Any]] = []
        for _, r in inter.iterrows():
            area_in = float(r["inter_km2"])
            if area_in < 0.01:
                continue
            code = str(r["PRO_COM_T"]).zfill(6)
            tot_area = com_area_km2[code]
            rows.append(
                {
                    "pro_com_t": code,
                    "pro_com_int": int(code),
                    "comune": str(r["COMUNE"]),
                    "cod_reg": str(int(r["COD_REG"])).zfill(2),
                    "cod_uts": str(int(r["COD_UTS"])).zfill(3),
                    "basin": basin_label,
                    "lau_total_km2": round(tot_area, 3),
                    "inter_km2": round(area_in, 3),
                    "lau_share_inside_basin": round(area_in / tot_area, 4),
                    "wholly_contained_ge_99pct": (area_in / tot_area) >= 0.99,
                }
            )
        rows.sort(key=lambda x: x["pro_com_t"])
        return rows

    # Secchia (ITB)
    basins_po = gpd.read_file(ADBPO_BASINS_SHP)
    sec_mask = basins_po.apply(
        lambda r: any("secchia" in str(v).lower() for v in r.values), axis=1
    )
    sec_geom_3035 = basins_po[sec_mask].to_crs("EPSG:3035").geometry.union_all()
    sec_laus = _intersect_basin(sec_geom_3035, "ITB_SECCHIA")

    # Ombrone Grossetano (ITC, TOS01005791)
    sir_gj = json.loads(SIR_BACINI_GEOJSON.read_text(encoding="utf-8"))
    omb_feat = next(
        f for f in sir_gj["features"] if (f["properties"].get("id_stazion") or "").strip() == "TOS01005791"
    )
    t_3003_3035 = Transformer.from_crs("EPSG:3003", "EPSG:3035", always_xy=True).transform
    omb_geom_3035 = transform(t_3003_3035, shape(omb_feat["geometry"]))
    omb_laus = _intersect_basin(omb_geom_3035, "ITC_OMBRONE_SASSO")

    return sec_laus, omb_laus


def run_downloads() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    known_sources = _load_known_sources()

    sec_laus, omb_laus = _compute_99_pilot_municipalities()
    all_codes = sorted({r["pro_com_t"] for r in sec_laus + omb_laus})
    print(f"Target pilot LAUs: Secchia={len(sec_laus)}, Ombrone={len(omb_laus)}, unique={len(all_codes)}")

    # 1. IdroGEO national municipal indicators JSON
    out_idro, _, prov_idro = download_official_dataset(
        url=IDROGEO_COMUNI_URL,
        dest_path=RAW_DIR / "idrogeo_pir_comuni.json",
        dataset_id="ispra_idrogeo_pir_comuni_indicators",
        source_id="HAZ_FLUVIAL_IDROGEO",
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        reference_period="2021-2024",
        license_name="CC-BY-SA-4.0_ISPRA_IdroGEO",
        version="2026-12-07",
        known_sources=known_sources,
        timeout_s=120,
    )
    print(f"[OK] {out_idro.name}: {out_idro.stat().st_size:,} B | sha256={prov_idro.sha256[:16]}...")

    # 1b. Fetch IdroGEO municipal detail records (/api/pir/comuni/<pro_com>) for all pilot LAUs
    import ssl
    import urllib.request

    ctx = ssl.create_default_context()
    details: list[dict[str, Any]] = []
    for code in all_codes:
        detail_url = f"{IDROGEO_COMUNI_URL}/{int(code)}"
        req = urllib.request.Request(detail_url, headers={"User-Agent": DEFAULT_USER_AGENT})
        with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
            details.append(json.loads(resp.read().decode("utf-8")))
    details_path = RAW_DIR / "idrogeo_pir_pilot_details.json"
    details_path.write_text(json.dumps(details, ensure_ascii=False), encoding="utf-8")
    _, prov_det = register_raw_file_with_manifest(
        data_path=details_path,
        dataset_id="ispra_idrogeo_pir_pilot_lau_details",
        source_id="HAZ_FLUVIAL_IDROGEO",
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        url=f"{IDROGEO_COMUNI_URL}/<pro_com>",
        reference_period="2021-2024",
        license_name="CC-BY-SA-4.0_ISPRA_IdroGEO",
        version="2026-12-07",
        known_sources=known_sources,
    )
    print(
        f"[OK] {details_path.name}: {details_path.stat().st_size:,} B "
        f"({len(details)} LAUs) | sha256={prov_det.sha256[:16]}..."
    )

    # 2. ISTAT SDMX 22_289 Popolazione residente (2021-2025) in <=25-LAU batches (IIS path-segment cap)
    chunk_size = 25
    for idx in range(0, len(all_codes), chunk_size):
        chunk = all_codes[idx : idx + chunk_size]
        part_num = idx // chunk_size + 1
        codes_part = "+".join(chunk)
        pop_url = (
            f"https://esploradati.istat.it/SDMXWS/rest/data/22_289/"
            f"A.{codes_part}.JAN.9.TOTAL.99?startPeriod=2021&endPeriod=2025"
        )
        out_pop, _, prov_pop = download_official_dataset(
            url=pop_url,
            dest_path=RAW_DIR / f"istat_popres_pilot_part{part_num}.csv",
            dataset_id=f"istat_sdmx_22_289_popres_pilot_part{part_num}",
            source_id="EXP_ISTAT_CENSUS_ACCOUNTS",
            epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
            reference_period="2021-2025",
            license_name="CC-BY-4.0_ISTAT",
            version="2026-12-07",
            known_sources=known_sources,
            timeout_s=120,
            extra_headers={"Accept": "text/csv"},
        )
        print(f"[OK] {out_pop.name}: {out_pop.stat().st_size:,} B | sha256={prov_pop.sha256[:16]}...")

        asia_url = (
            f"https://esploradati.istat.it/SDMXWS/rest/data/183_285/"
            f"A.{codes_part}..0010.TOTAL?startPeriod=2021&endPeriod=2024"
        )
        out_asia, _, prov_asia = download_official_dataset(
            url=asia_url,
            dest_path=RAW_DIR / f"istat_asia_ul_pilot_part{part_num}.csv",
            dataset_id=f"istat_sdmx_183_285_asia_ul_pilot_part{part_num}",
            source_id="EXP_ISTAT_ASIA",
            epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
            reference_period="2021-2024",
            license_name="CC-BY-4.0_ISTAT",
            version="2026-12-07",
            known_sources=known_sources,
            timeout_s=120,
            extra_headers={"Accept": "text/csv"},
        )
        print(f"[OK] {out_asia.name}: {out_asia.stat().st_size:,} B | sha256={prov_asia.sha256[:16]}...")

    # 4. Agenzia delle Entrate Statistiche Catastali 2025 (Tabelle2025.zip — administrative stock only)
    out_cat, _, prov_cat = download_official_dataset(
        url=ADE_CATASTO_2025_URL,
        dest_path=RAW_DIR / "ade_catasto_tabelle2025.zip",
        dataset_id="ade_statistiche_catastali_tabelle2025",
        source_id="EXP_ADE_CATASTO_2025",
        epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
        reference_period="2025",
        license_name="AdE_Attribution_Administrative_Cadastral_Stock_Only",
        version="2025",
        known_sources=known_sources,
        timeout_s=120,
    )
    print(f"[OK] {out_cat.name}: {out_cat.stat().st_size:,} B | sha256={prov_cat.sha256[:16]}...")


def _audit_idrogeo(
    idro_by_procom: dict[int, dict[str, Any]],
    laus: list[dict[str, Any]],
) -> dict[str, Any]:
    matched = 0
    missing_codes: list[str] = []
    nested_monotonic_count = 0
    naive_sum_exceeds_100pct_count = 0
    p1_exceeds_arkmq_count = 0
    landslide_disjoint_ok_count = 0
    mutually_exclusive_validated_count = 0
    sample_records: list[dict[str, Any]] = []

    for lau in laus:
        rec = idro_by_procom.get(lau["pro_com_int"])
        if rec is None or rec.get("ar_kmq") is None:
            missing_codes.append(lau["pro_com_t"])
            continue
        matched += 1
        ar_kmq = float(rec["ar_kmq"])
        p3 = float(rec["ar_id_p3"])
        p2 = float(rec["ar_id_p2"])
        p1 = float(rec["ar_id_p1"])

        # 1. Validate raw nested/cumulative flood hierarchy (P3 <= P2 <= P1) WITHOUT imposing mutual exclusivity
        cum = validate_cumulative_flood_hazard_hierarchy(p3, p2, p1, ar_kmq)
        nested_monotonic_count += 1
        if ar_kmq > 0 and (p3 + p2 + p1) > ar_kmq + 1e-3:
            naive_sum_exceeds_100pct_count += 1
        if cum.boundary_vintage_excess > 1e-3:
            p1_exceeds_arkmq_count += 1

        # 2. Explicitly decompose cumulative flood areas into disjoint increments before post-classification check
        decomposed = decompose_cumulative_flood_to_mutually_exclusive_shares(
            p3, p2, p1, ar_kmq, priority_rule="P3 > P2 > P1"
        )
        mutually_exclusive_validated_count += 1

        # 3. Validate landslides separately as natively mutually exclusive classes (P4/P3/P2/P1/AA)
        fr_p4 = float(rec["ar_fr_p4"])
        fr_p3 = float(rec["ar_fr_p3"])
        fr_p2 = float(rec["ar_fr_p2"])
        fr_p1 = float(rec["ar_fr_p1"])
        fr_aa = float(rec["ar_fr_aa"])
        validate_mutually_exclusive_landslide_areas(fr_p4, fr_p3, fr_p2, fr_p1, fr_aa, ar_kmq)
        landslide_disjoint_ok_count += 1
        fr_sum = fr_p4 + fr_p3 + fr_p2 + fr_p1 + fr_aa

        if len(sample_records) < 5:
            sample_records.append(
                {
                    "pro_com_t": lau["pro_com_t"],
                    "comune": lau["comune"],
                    "lau_share_inside_basin": lau["lau_share_inside_basin"],
                    "ar_kmq_idrogeo": ar_kmq,
                    "raw_nested_km2": {"P3": p3, "P2": p2, "P1": p1},
                    "naive_sum_pct_of_lau": round(((p3 + p2 + p1) / ar_kmq) * 100.0, 2) if ar_kmq else 0.0,
                    "post_decomposition_mutually_exclusive_shares": {
                        "P3": round(decomposed.p3_share, 4),
                        "P2_only": round(decomposed.p2_only_share, 4),
                        "P1_only": round(decomposed.p1_only_share, 4),
                        "unclassified": round(decomposed.unclassified_share, 4),
                    },
                    "landslide_sum_km2_separate": round(fr_sum, 3),
                }
            )

    return {
        "target_lau_count": len(laus),
        "matched_lau_count": matched,
        "missing_lau_codes": missing_codes,
        "wholly_contained_lau_count": sum(1 for x in laus if x["wholly_contained_ge_99pct"]),
        "partial_border_lau_count": sum(1 for x in laus if not x["wholly_contained_ge_99pct"]),
        "hydraulic_p3_le_p2_le_p1_monotonic_count": nested_monotonic_count,
        "naive_p3_plus_p2_plus_p1_exceeds_100pct_count": naive_sum_exceeds_100pct_count,
        "p1_exceeds_ar_kmq_boundary_vintage_count": p1_exceeds_arkmq_count,
        "mutually_exclusive_contract_validated_count": mutually_exclusive_validated_count,
        "landslide_classes_disjoint_separate_ok_count": landslide_disjoint_ok_count,
        "semantics_conclusion": (
            "Hydraulic flood classes (ar_id_p3, ar_id_p2, ar_id_p1) in IdroGEO API are NESTED/CUMULATIVE "
            "(P3 subset P2 subset P1) and are validated raw via `validate_cumulative_flood_hazard_hierarchy` "
            "(NEVER forced to be mutually exclusive raw). Disjoint territorial increments (P3, P2-P3, P1-P2) "
            "are produced only via explicit transformation `decompose_cumulative_flood_to_mutually_exclusive_shares`. "
            "Landslide classes (ar_fr_p4..p1, aa) are natively MUTUALLY EXCLUSIVE and validated separately via "
            "`validate_mutually_exclusive_landslide_areas`."
        ),
        "sample_municipalities": sample_records,
    }


def run_inspection() -> dict[str, Any]:
    known_sources = _load_known_sources()

    # 1. Verify all Gate 1.3 raw files + SHA-256 manifests
    manifests_verified: list[dict[str, Any]] = []
    for mp in sorted(RAW_DIR.glob("*.manifest.json")):
        dp = Path(str(mp).removesuffix(".manifest.json"))
        prov = verify_dataset_bundle(dp, mp, known_sources=known_sources, stage="raw")
        manifests_verified.append(
            {
                "file": dp.name,
                "dataset_id": prov.dataset_id,
                "source_id": prov.source_id,
                "epistemic_class": prov.epistemic_class.value,
                "bytes": dp.stat().st_size,
                "sha256": prov.sha256,
            }
        )

    sec_laus, omb_laus = _compute_99_pilot_municipalities()

    # 2. Audit IdroGEO using full municipal detail payload (no silent 0.0 coercion)
    idro_index = json.loads((RAW_DIR / "idrogeo_pir_comuni.json").read_text(encoding="utf-8"))
    idro_details = json.loads(
        (RAW_DIR / "idrogeo_pir_pilot_details.json").read_text(encoding="utf-8")
    )
    idro_by_procom = {int(r["pro_com"]): r for r in idro_details if r.get("pro_com") is not None}
    idro_audit = {
        "national_records_in_index_api": len(idro_index),
        "pilot_detail_records_fetched": len(idro_details),
        "vintage_denominator_note": (
            "In ISPRA IdroGEO detail JSON, flood exposure shares (popidp*, edidp*, imidp*) use "
            "2011 census/ASIA denominators (pop_res011, ed_tot011, im_tot011), whereas landslide "
            "exposure shares use 2021 denominators (pop_res021, ed_tot, im_tot)."
        ),
        "secchia_itb": _audit_idrogeo(idro_by_procom, sec_laus),
        "ombrone_itc": _audit_idrogeo(idro_by_procom, omb_laus),
    }

    # 3. Audit ISTAT SDMX 22_289 Popolazione residente (2021-2025) across all raw chunk files
    pop_rows: dict[tuple[str, str], float] = {}
    for pop_csv in sorted(RAW_DIR.glob("istat_popres_pilot_part*.csv")):
        with pop_csv.open("r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                area = str(r.get("REF_AREA", "")).zfill(6)
                yr = str(r.get("TIME_PERIOD", "")).strip()
                val_s = str(r.get("OBS_VALUE", "")).strip()
                if val_s:
                    pop_rows[(area, yr)] = float(val_s)

    def _summarize_pop(laus: list[dict[str, Any]], year: str = "2025") -> dict[str, Any]:
        vals = [pop_rows.get((x["pro_com_t"], year)) for x in laus]
        units = [x["pro_com_t"] for x in laus]
        miss = inspect_missing_values(
            vals, units, source_id="EXP_ISTAT_CENSUS_ACCOUNTS", allow_explicit_state=True
        )
        whole_pop = sum(
            pop_rows[(x["pro_com_t"], year)]
            for x in laus
            if x["wholly_contained_ge_99pct"] and (x["pro_com_t"], year) in pop_rows
        )
        partial_lau_pop = sum(
            pop_rows[(x["pro_com_t"], year)]
            for x in laus
            if (not x["wholly_contained_ge_99pct"]) and (x["pro_com_t"], year) in pop_rows
        )
        return {
            "reference_year": year,
            "target_lau_count": len(laus),
            "observed_lau_count": sum(1 for v in vals if v is not None),
            "missing_lau_count": len(miss.affected_units) if miss else 0,
            "wholly_contained_lau_pop_observed": round(whole_pop),
            "partial_border_lau_full_municipal_pop_NOT_basin_attributed": round(partial_lau_pop),
            "governance_note": (
                "Observed municipal population (DIRECT_OBSERVATION) is strictly separated between "
                "wholly-contained LAUs and partial border LAUs; basin allocation of partial LAUs "
                "requires census-section/population-grid disaggregation (STATISTICAL_ESTIMATE) in Phase 2-3."
            ),
        }

    pop_audit = {
        "dataflow": "ISTAT SDMX 22_289 (Popolazione residente al 1 gennaio)",
        "epistemic_class": "DIRECT_OBSERVATION",
        "secchia_itb": _summarize_pop(sec_laus, "2025"),
        "ombrone_itc": _summarize_pop(omb_laus, "2025"),
    }

    # 4. Audit ISTAT SDMX 183_285 ASIA Unita' locali & addetti (2021-2024) across all raw chunk files
    asia_lu: dict[tuple[str, str], float] = {}
    asia_empl: dict[tuple[str, str], float] = {}
    asia_datatypes: set[str] = set()
    other_dt_samples: dict[str, float] = {}
    for asia_csv in sorted(RAW_DIR.glob("istat_asia_ul_pilot_part*.csv")):
        with asia_csv.open("r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                area = str(r.get("REF_AREA", "")).zfill(6)
                yr = str(r.get("TIME_PERIOD", "")).strip()
                dt = str(r.get("DATA_TYPE", "")).strip()
                asia_datatypes.add(dt)
                val_s = str(r.get("OBS_VALUE", "")).strip()
                if not val_s:
                    continue
                if dt not in other_dt_samples:
                    other_dt_samples[dt] = float(val_s)
                if dt == "LU":
                    asia_lu[(area, yr)] = float(val_s)
                elif dt == "LUEMPDAA":
                    asia_empl[(area, yr)] = float(val_s)

    def _summarize_asia(laus: list[dict[str, Any]], year: str = "2024") -> dict[str, Any]:
        vals_lu = [asia_lu.get((x["pro_com_t"], year)) for x in laus]
        vals_emp = [asia_empl.get((x["pro_com_t"], year)) for x in laus]
        units = [x["pro_com_t"] for x in laus]
        miss_lu = inspect_missing_values(
            vals_lu, units, source_id="EXP_ISTAT_ASIA", allow_explicit_state=True
        )
        miss_emp = inspect_missing_values(
            vals_emp, units, source_id="EXP_ISTAT_ASIA", allow_explicit_state=True
        )
        whole_lu = sum(
            asia_lu[(x["pro_com_t"], year)]
            for x in laus
            if x["wholly_contained_ge_99pct"] and (x["pro_com_t"], year) in asia_lu
        )
        partial_lu = sum(
            asia_lu[(x["pro_com_t"], year)]
            for x in laus
            if (not x["wholly_contained_ge_99pct"]) and (x["pro_com_t"], year) in asia_lu
        )
        whole_emp = sum(
            asia_empl[(x["pro_com_t"], year)]
            for x in laus
            if x["wholly_contained_ge_99pct"] and (x["pro_com_t"], year) in asia_empl
        )
        partial_emp = sum(
            asia_empl[(x["pro_com_t"], year)]
            for x in laus
            if (not x["wholly_contained_ge_99pct"]) and (x["pro_com_t"], year) in asia_empl
        )
        return {
            "reference_year": year,
            "target_lau_count": len(laus),
            "observed_lu_lau_count": sum(1 for v in vals_lu if v is not None),
            "observed_employees_lau_count": sum(1 for v in vals_emp if v is not None),
            "missing_lu_lau_count": len(miss_lu.affected_units) if miss_lu else 0,
            "missing_employees_lau_count": len(miss_emp.affected_units) if miss_emp else 0,
            "wholly_contained_lau_local_units_observed": round(whole_lu),
            "partial_border_lau_full_municipal_local_units_NOT_basin_attributed": round(partial_lu),
            "wholly_contained_lau_employees_observed": round(whole_emp, 1),
            "partial_border_lau_full_municipal_employees_NOT_basin_attributed": round(partial_emp, 1),
        }

    asia_audit = {
        "dataflow": "ISTAT SDMX 183_285 (ASIA Unita' locali e addetti, NACE=0010, SIZE=TOTAL)",
        "epistemic_class": "DIRECT_OBSERVATION",
        "data_types_present": sorted(asia_datatypes),
        "sample_value_by_data_type": other_dt_samples,
        "secchia_itb": _summarize_asia(sec_laus, "2024"),
        "ombrone_itc": _summarize_asia(omb_laus, "2024"),
    }

    # 5. Audit AdE Statistiche Catastali 2025 (Tabelle2025.zip)
    cat_zip = RAW_DIR / "ade_catasto_tabelle2025.zip"
    pilot_prov_codes = {"MN", "RE", "MO", "LU", "AR", "SI", "GR"}
    gruppo_a_preview: list[str] = []
    gruppo_a_provinces_matched: set[str] = set()
    with zipfile.ZipFile(cat_zip) as zf:
        cat_members = [
            {"name": info.filename, "size_bytes": info.file_size} for info in zf.infolist()
        ]
        if "Gruppo_A.csv" in zf.namelist():
            raw_a = zf.read("Gruppo_A.csv").decode("latin-1", errors="replace").splitlines()
            gruppo_a_preview = raw_a[:5]
            for line in raw_a[1:]:
                parts = line.split(";")
                if len(parts) >= 3 and parts[2].strip().upper() in pilot_prov_codes:
                    gruppo_a_provinces_matched.add(parts[2].strip().upper())
    cat_audit = {
        "archive": cat_zip.name,
        "epistemic_class": "DIRECT_OBSERVATION",
        "usage_constraint": (
            "Fonte amministrativa e catastale complementare di consistenza/struttura (Gruppi A-F); "
            "NON rappresenta valore di mercato, valore assicurabile o valore economico esposto."
        ),
        "member_count": len(cat_members),
        "members": cat_members[:30],
        "gruppo_a_header_and_sample_rows": gruppo_a_preview,
        "pilot_provinces_matched_in_gruppo_a": sorted(gruppo_a_provinces_matched),
    }

    result = {
        "pilot_scope": {
            "secchia_itb_lau_count": len(sec_laus),
            "ombrone_itc_lau_count": len(omb_laus),
            "total_unique_pilot_lau": len({r["pro_com_t"] for r in sec_laus + omb_laus}),
            "scale_warning": (
                "Municipal (LAU) tables are NEVER used as direct substitutes for hydrographic subbasin "
                "units. Wholly-contained and partial border LAUs are tracked separately."
            ),
        },
        "verified_manifests": manifests_verified,
        "idrogeo_audit": idro_audit,
        "istat_popres_audit": pop_audit,
        "istat_asia_audit": asia_audit,
        "ade_catasto_2025_audit": cat_audit,
    }

    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote Gate 1.3 inspection report to {OUTPUT_JSON}")
    print(
        f"IdroGEO: Secchia={idro_audit['secchia_itb']['matched_lau_count']}/{len(sec_laus)} "
        f"(naive_sum>100%: {idro_audit['secchia_itb']['naive_p3_plus_p2_plus_p1_exceeds_100pct_count']}), "
        f"Ombrone={idro_audit['ombrone_itc']['matched_lau_count']}/{len(omb_laus)} "
        f"(naive_sum>100%: {idro_audit['ombrone_itc']['naive_p3_plus_p2_plus_p1_exceeds_100pct_count']})"
    )
    print(
        f"ISTAT Pop 2025: Secchia={pop_audit['secchia_itb']['observed_lau_count']}/{len(sec_laus)}, "
        f"Ombrone={pop_audit['ombrone_itc']['observed_lau_count']}/{len(omb_laus)}"
    )
    print(
        f"ISTAT ASIA 2024: Secchia={asia_audit['secchia_itb']['observed_lu_lau_count']}/{len(sec_laus)}, "
        f"Ombrone={asia_audit['ombrone_itc']['observed_lu_lau_count']}/{len(omb_laus)} "
        f"| data_types={sorted(asia_datatypes)}"
    )
    print(f"AdE Catasto 2025: {len(cat_members)} archive members")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 1.3 independent acquisition and audit.")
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
