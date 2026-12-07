"""Gate 1.2 integrated hydrometeorological audit (reference window 2004-2025).

Performs strictly empirical, zero-interpolation quality and completeness audits for:
1. Ombrone Grossetano (ITC) — SIR Toscana daily rainfall (13 gauges) and discharge (TOS01005791):
   - Actual daily coverage in 2004-01-01..2025-12-31 (8,036 days) without artificial gap filling.
   - Missingness %, maximum contiguous gap (days + date span), inactivity spells (>= 30 days).
   - Full annual and total breakdown of SIR quality flags (V=Validato, P=Prevalidato,
     R=Ricostruito, N=Non Validato, @=Mancante) explicitly highlighting the transition
     from V to P (never treated as interchangeable).
   - Unit homogeneity check and explicit tracking of pending SIR station/rating-curve metadata.
2. Secchia (ITB) — ARPAE Dext3r historical CSV extracts under
   data/raw/phase1_hydrometeo/secchia_itb/dext3r/:
   - Clearly separates NOT_ACQUIRED_RAW_ABSENT / CHECK_NOT_EXECUTABLE when CSVs are not yet
     deposited (NEVER simulates or extrapolates missing series).
   - When CSVs are present, optionally registers immutable SHA-256 manifests
     (--register-dext3r-manifests), distinguishes discharge vs water level vs indirect
     measurements vs rainfall, computes exact daily coverage/gaps/flags in 2004-2025,
     and evaluates HydrometeoNetworkAssessment.

Usage:
    python scripts/phase1_audit_gate12_hydrometeo.py
    python scripts/phase1_audit_gate12_hydrometeo.py --register-dext3r-manifests
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from water_risk.acquisition.downloader import register_raw_file_with_manifest
from water_risk.contracts import (
    EpistemicClass,
    GovernanceViolationError,
    verify_dataset_bundle,
)

SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
SIR_DIR = REPO_ROOT / "data" / "raw" / "phase1_itc_ombrone"
SIR_META_DIR = SIR_DIR / "sir_metadata"
DEXT3R_DIR = REPO_ROOT / "data" / "raw" / "phase1_hydrometeo" / "secchia_itb" / "dext3r"
OUTPUT_JSON = REPO_ROOT / "outputs" / "phase1_gate12_hydrometeo_audit.json"

WINDOW_START = date(2004, 1, 1)
WINDOW_END = date(2025, 12, 31)
WINDOW_DAYS = (WINDOW_END - WINDOW_START).days + 1  # 8,036 days


def _all_window_dates() -> list[date]:
    return [WINDOW_START + timedelta(days=i) for i in range(WINDOW_DAYS)]


def _compute_gap_metrics(valid_dates: set[date]) -> dict[str, Any]:
    """Compute exact missing days, max gap span, gap distribution, and >=30d inactivity spells."""
    dates = _all_window_dates()
    missing_count = 0
    cur_start: date | None = None
    cur_len = 0
    gaps: list[tuple[int, date, date]] = []

    for d in dates:
        if d not in valid_dates:
            missing_count += 1
            if cur_start is None:
                cur_start = d
                cur_len = 1
            else:
                cur_len += 1
        elif cur_start is not None:
            gaps.append((cur_len, cur_start, d - timedelta(days=1)))
            cur_start = None
            cur_len = 0
    if cur_start is not None:
        gaps.append((cur_len, cur_start, dates[-1]))

    max_gap = max(gaps, key=lambda x: x[0]) if gaps else (0, None, None)
    inactive_spells = [
        {"days": g[0], "start": g[1].isoformat(), "end": g[2].isoformat()}
        for g in gaps
        if g[0] >= 30
    ]
    return {
        "window_days": WINDOW_DAYS,
        "valid_days_in_window": WINDOW_DAYS - missing_count,
        "missing_days_in_window": missing_count,
        "missing_pct": round((missing_count / WINDOW_DAYS) * 100.0, 3),
        "total_gap_spells": len(gaps),
        "max_gap_days": max_gap[0],
        "max_gap_span": (
            f"{max_gap[1].isoformat()}..{max_gap[2].isoformat()}" if max_gap[1] and max_gap[2] else None
        ),
        "inactivity_spells_ge_30d_count": len(inactive_spells),
        "inactivity_spells_ge_30d": inactive_spells[:15],
    }


def _parse_iso_date(raw: str) -> date | None:
    s = (raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt).date()
        except ValueError:
            continue
    return None


def _audit_ombrone_sir() -> dict[str, Any]:
    rain_files = [
        p for p in sorted(SIR_DIR.glob("p_TOS*.json")) if not p.name.endswith(".manifest.json")
    ]
    q_file = SIR_DIR / "q_TOS01005791_sasso_dombrone.json"

    if not rain_files or not q_file.is_file():
        return {
            "execution_status": "CHECK_NOT_EXECUTABLE",
            "reason": "NOT_ACQUIRED_RAW_ABSENT: SIR Toscana JSON files absent on disk.",
        }

    stations_report: list[dict[str, Any]] = []
    units_seen: dict[str, set[str]] = defaultdict(set)

    for fpath in [*rain_files, q_file]:
        payload = json.loads(fpath.read_text(encoding="utf-8"))
        props = payload.get("properties", {})
        code = str(props.get("Codice", fpath.stem))
        name = str(props.get("Nome", ""))
        var_type = "discharge" if fpath == q_file else "precipitation"
        unit = str(props.get("UnitaMisura", ""))
        units_seen[var_type].add(unit)

        series = props.get("SerieDati", [])
        all_valid_dates: list[date] = []
        win_valid_dates: set[date] = set()
        flag_counts_win: Counter[str] = Counter()
        flags_by_year: dict[int, Counter[str]] = defaultdict(Counter)

        for rec in series:
            d = _parse_iso_date(str(rec.get("Data", "")))
            if d is None:
                continue
            val = rec.get("Valore")
            flag = str(rec.get("TipoValore") or "").strip() or "EMPTY"
            is_valid_num = False
            if val is not None and str(val).strip() != "" and flag != "@":
                try:
                    float(str(val).replace(",", "."))
                    is_valid_num = True
                except ValueError:
                    is_valid_num = False

            if is_valid_num:
                all_valid_dates.append(d)
            if WINDOW_START <= d <= WINDOW_END:
                flag_counts_win[flag] += 1
                flags_by_year[d.year][flag] += 1
                if is_valid_num:
                    win_valid_dates.add(d)

        gap_stats = _compute_gap_metrics(win_valid_dates)

        # Identify transition from predominantly V (Validato) to P (Prevalidato)
        first_p_year = next(
            (yr for yr in sorted(flags_by_year) if flags_by_year[yr].get("P", 0) > 0),
            None,
        )
        last_v_year = next(
            (yr for yr in sorted(flags_by_year, reverse=True) if flags_by_year[yr].get("V", 0) > 0),
            None,
        )
        years_predominantly_p = [
            yr
            for yr in sorted(flags_by_year)
            if flags_by_year[yr].get("P", 0) > flags_by_year[yr].get("V", 0)
        ]

        stations_report.append(
            {
                "file": fpath.name,
                "station_code": code,
                "station_name": name,
                "variable_family": var_type,
                "sir_tipo_dati": props.get("TipoDati"),
                "unit": unit,
                "elevation": props.get("Quota"),
                "full_record_first_valid_date": min(all_valid_dates).isoformat() if all_valid_dates else None,
                "full_record_last_valid_date": max(all_valid_dates).isoformat() if all_valid_dates else None,
                "window_2004_2025": gap_stats,
                "flag_counts_2004_2025": dict(flag_counts_win),
                "v_to_p_transition_audit": {
                    "last_year_with_V_validato": last_v_year,
                    "first_year_with_P_prevalidato": first_p_year,
                    "years_predominantly_P_not_interchangeable_with_V": years_predominantly_p,
                    "annual_flag_counts": {str(yr): dict(c) for yr, c in sorted(flags_by_year.items())},
                },
                "admissible_in_2004_2025_quantitative_only": (
                    gap_stats["missing_pct"] <= 10.0 and gap_stats["max_gap_days"] <= 180
                ),
            }
        )

    meta_files = sorted(SIR_META_DIR.glob("*")) if SIR_META_DIR.is_dir() else []
    meta_files = [p for p in meta_files if p.is_file() and not p.name.endswith(".manifest.json")]
    meta_status = (
        "ACQUIRED_AND_PRESENT"
        if meta_files
        else "NOT_ACQUIRED_AWAITING_SIR_TOSCANA_RESPONSE"
    )

    n_rain_ok = sum(
        1
        for s in stations_report
        if s["variable_family"] == "precipitation" and s["admissible_in_2004_2025_quantitative_only"]
    )
    q_ok = any(
        s["variable_family"] == "discharge" and s["admissible_in_2004_2025_quantitative_only"]
        for s in stations_report
    )

    return {
        "execution_status": "EXECUTED_QUANTITATIVE_ONLY_METADATA_PENDING"
        if not meta_files
        else "EXECUTED_FULL",
        "basin": "Ombrone Grossetano a Sasso d'Ombrone (ITC)",
        "gate12_three_tier_status": {
            "ACQUISITION_COMPLETE": True,
            "SERIES_QUALITY_AUDITED": True,
            "STATION_METADATA_VALIDATED": bool(meta_files),
            "individual_promotion_eligible": False,
            "independent_from_other_pilot_basin": True,
        },
        "reference_window": f"{WINDOW_START.isoformat()}..{WINDOW_END.isoformat()}",
        "unit_homogeneity": {k: sorted(v) for k, v in units_seen.items()},
        "rain_gauges_total": len(rain_files),
        "rain_gauges_admissible_quantitative_2004_2025": n_rain_ok,
        "discharge_TOS01005791_admissible_quantitative_2004_2025": q_ok,
        "historical_metadata_and_rating_curves_status": meta_status,
        "historical_metadata_files": [p.name for p in meta_files],
        "governance_note": (
            "SIR flags V (Validato) and P (Prevalidato) are strictly distinguished and NOT "
            "interchangeable. Gate 1.2 for Ombrone remains OPEN until SIR Toscana confirms "
            "relocations, instrument changes, rating-curve history for TOS01005791, and P-flag semantics."
        ),
        "stations": stations_report,
    }


def _classify_dext3r_variable(var_text: str) -> str:
    low = var_text.lower()
    if any(k in low for k in ("b13011", "precip", "pioggia", "pluv")):
        return "precipitation"
    if any(k in low for k in ("b13226", "portata", "discharge", "deflusso")):
        return "discharge_direct_or_derived"
    if any(k in low for k in ("b13215", "livello", "idrometr", "stage")):
        return "water_level_NOT_discharge"
    return "unclassified_verify_variable_metadata"


def _audit_secchia_dext3r(*, register_manifests: bool) -> dict[str, Any]:
    csv_files = sorted(DEXT3R_DIR.glob("*.csv")) if DEXT3R_DIR.is_dir() else []
    if not csv_files:
        return {
            "execution_status": "CHECK_NOT_EXECUTABLE",
            "data_status": "NOT_ACQUIRED_RAW_ABSENT",
            "expected_directory": str(DEXT3R_DIR.relative_to(REPO_ROOT)).replace("\\", "/"),
            "basin": "Secchia (ITB)",
            "gate12_three_tier_status": {
                "ACQUISITION_COMPLETE": False,
                "SERIES_QUALITY_AUDITED": False,
                "STATION_METADATA_VALIDATED": False,
                "individual_promotion_eligible": False,
                "independent_from_other_pilot_basin": True,
            },
            "reason": (
                "ARPAE Dext3r historical CSV extracts (2004-2025) have not yet been deposited "
                "on disk. No synthetic data or interpolation is performed."
            ),
            "ready_checks_when_deposited": [
                "Immutable SHA-256 manifest registration (preserving original CSVs untouched)",
                "Explicit separation of discharge (m3/s), water level (m), indirect estimates, and rainfall (mm)",
                "Actual daily coverage, missingness %, max gap span, and >=30d inactivity spells in 2004-2025",
                "Quality flag breakdown and unit homogeneity verification",
            ],
        }

    known_sources = set(yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"].keys())
    file_audits: list[dict[str, Any]] = []

    for cpath in csv_files:
        mpath = Path(f"{cpath}.manifest.json")
        if register_manifests and not mpath.is_file():
            var_guess = _classify_dext3r_variable(cpath.name)
            src_id = "HAZ_METEO_SCIA_ARPA" if var_guess == "precipitation" else "HAZ_HYDRO_ARPA_ISPRA"
            register_raw_file_with_manifest(
                data_path=cpath,
                dataset_id=f"arpae_dext3r_secchia_{cpath.stem}",
                source_id=src_id,
                epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
                url="https://simc.arpae.it/dext3r/",
                reference_period="2004-2025_dext3r_extract",
                license_name="CC-BY-4.0_ARPAE_Emilia_Romagna",
                version=datetime.now(UTC).strftime("%Y-%m-%d"),
                known_sources=known_sources,
            )

        manifest_verified = False
        if mpath.is_file():
            try:
                verify_dataset_bundle(cpath, mpath, known_sources=known_sources, stage="raw")
                manifest_verified = True
            except (GovernanceViolationError, OSError, ValueError):
                manifest_verified = False

        # Parse generic Dext3r CSV schema (auto-detect delimiter , or ;)
        raw_text = cpath.read_text(encoding="utf-8", errors="replace")
        first_line = raw_text.splitlines()[0] if raw_text.splitlines() else ""
        delim = ";" if first_line.count(";") > first_line.count(",") else ","
        reader = csv.DictReader(raw_text.splitlines(), delimiter=delim)
        headers = reader.fieldnames or []

        date_col = next((h for h in headers if any(k in h.lower() for k in ("data", "date", "time", "inizio"))), None)
        val_col = next((h for h in headers if any(k in h.lower() for k in ("val", "value", "misura", "dato"))), None)
        stn_col = next((h for h in headers if any(k in h.lower() for k in ("staz", "station", "cod", "ident"))), None)
        var_col = next((h for h in headers if any(k in h.lower() for k in ("var", "bcode", "param"))), None)
        flag_col = next((h for h in headers if any(k in h.lower() for k in ("flag", "qual", "valid"))), None)

        per_station_dates: dict[str, set[date]] = defaultdict(set)
        per_station_flags: dict[str, Counter[str]] = defaultdict(Counter)
        variables_seen: set[str] = set()
        row_count = 0

        for row in reader:
            row_count += 1
            stn = str(row.get(stn_col, cpath.stem)).strip() if stn_col else cpath.stem
            if var_col and row.get(var_col):
                variables_seen.add(str(row[var_col]).strip())
            d = _parse_iso_date(str(row.get(date_col, ""))) if date_col else None
            if d is None or not (WINDOW_START <= d <= WINDOW_END):
                continue
            fl = str(row.get(flag_col, "")).strip() if flag_col else "UNSPECIFIED"
            per_station_flags[stn][fl or "EMPTY"] += 1
            vraw = str(row.get(val_col, "")).strip() if val_col else ""
            if vraw != "":
                try:
                    float(vraw.replace(",", "."))
                    per_station_dates[stn].add(d)
                except ValueError:
                    pass

        var_families = sorted({_classify_dext3r_variable(v) for v in (variables_seen or {cpath.name})})
        station_summaries = {
            stn: {
                "window_2004_2025": _compute_gap_metrics(dts),
                "quality_flags": dict(per_station_flags[stn]),
            }
            for stn, dts in sorted(per_station_dates.items())
        }
        file_audits.append(
            {
                "file": cpath.name,
                "manifest_sha256_verified": manifest_verified,
                "row_count": row_count,
                "headers": headers,
                "detected_variable_families": var_families,
                "stations_detected": len(station_summaries),
                "stations": station_summaries,
            }
        )

    all_manifests_verified = all(fa["manifest_sha256_verified"] for fa in file_audits)
    return {
        "execution_status": "EXECUTED",
        "data_status": "ACQUIRED_AND_PRESENT",
        "basin": "Secchia (ITB)",
        "gate12_three_tier_status": {
            "ACQUISITION_COMPLETE": all_manifests_verified,
            "SERIES_QUALITY_AUDITED": True,
            "STATION_METADATA_VALIDATED": False,
            "individual_promotion_eligible": False,
            "independent_from_other_pilot_basin": True,
        },
        "csv_files_count": len(csv_files),
        "files": file_audits,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Gate 1.2 hydrometeo audit (2004-2025 window).")
    parser.add_argument(
        "--register-dext3r-manifests",
        action="store_true",
        help="Register SHA-256 manifests for any newly deposited Dext3r CSV files.",
    )
    args = parser.parse_args()

    omb = _audit_ombrone_sir()
    sec = _audit_secchia_dext3r(register_manifests=args.register_dext3r_manifests)

    report = {
        "created_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reference_window": f"{WINDOW_START.isoformat()}..{WINDOW_END.isoformat()}",
        "window_total_days": WINDOW_DAYS,
        "scope_note": (
            "Gate 1.2 hydrometeorological audit only. No synthetic series, no automatic gap "
            "interpolation, and no dataset_verified=true promotion."
        ),
        "ombrone_itc": omb,
        "secchia_itb": sec,
    }
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[Ombrone ITC] status={omb.get('execution_status')} | meta={omb.get('historical_metadata_and_rating_curves_status')}")
    if "stations" in omb:
        for st in omb["stations"]:
            w = st["window_2004_2025"]
            tr = st["v_to_p_transition_audit"]
            print(
                f"  {st['station_code']} ({st['variable_family'][:4]}): miss={w['missing_pct']}% | "
                f"max_gap={w['max_gap_days']}d | flags={st['flag_counts_2004_2025']} | "
                f"V_last={tr['last_year_with_V_validato']} P_first={tr['first_year_with_P_prevalidato']}"
            )
    print(f"[Secchia ITB] status={sec.get('execution_status')} | data_status={sec.get('data_status')}")
    print(f"Wrote Gate 1.2 audit to {OUTPUT_JSON}")


if __name__ == "__main__":
    main()
