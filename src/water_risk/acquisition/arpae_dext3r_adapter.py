"""Production ARPAE Dext3r ingestion & audit adapter for Gate 1.2 Linea B2 (Secchia ITB).

Enforces strict programmatic validation & separation:
  1. Explicit CSV schema recognition (required station, variable, unit, date, value columns);
  2. Unique station/variable/unit/network identification and catalog reconciliation;
  3. Exact tracking of missing, duplicate, and out-of-window dates;
  4. Preservation of raw values and raw quality flags (zero mutation of raw CSV);
  5. Strict 3-way separation between missing data, unvalidated data, and numeric zero (0.0);
  6. Rejection of CSVs that do not match a cataloged Secchia series (including external stations)
     or that declare mismatched variable/unit/network metadata;
  7. Strict prohibition on treating B13215 water level (M) as discharge (M**3/S) without a
     documented rating curve, and strict separation of simnpr vs idrost precipitation archives.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

from water_risk.validation.dataset_status import (
    DataAcquisitionStatus,
    DataQualityStatus,
    DatasetLifecycleStatus,
    ModelApprovalStatus,
    ScientificUseStatus,
)
from water_risk.validation.hydrometeo_diagnostics import (
    DailyObservation,
    build_controlled_test_lifecycle,
    compute_daily_gap_metrics,
    screen_extreme_daily_values,
)

DEFAULT_SECCHIA_CATALOG_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "gate12_secchia_dext3r_target_catalog.yaml"
)

DEXT3R_WINDOW_START = date(2004, 1, 1)
DEXT3R_WINDOW_END = date(2025, 12, 31)

MISSING_SENTINELS = frozenset({"", "-", "na", "nan", "null", "none", "@", "-9999", "-999", "-777"})
VALIDATED_FLAGS = frozenset({"V", "VALIDATO"})


class Dext3rContractError(ValueError):
    """Raised when a CSV violates ARPAE Dext3r schema, catalog, variable, unit, or network contracts."""


class Dext3rVariableKind(str, Enum):
    """Strict classification of ARPAE Dext3r hydrometeorological variables."""

    DISCHARGE_DAILY = "DISCHARGE_DAILY"  # 0,0,86400/1,-,-,-/B13226 (M**3/S)
    PRECIPITATION_DAILY = "PRECIPITATION_DAILY"  # 1,0,86400/1,-,-,-/B13011 (KG/M**2)
    WATER_LEVEL_NOT_DISCHARGE = "WATER_LEVEL_NOT_DISCHARGE"  # 254,0,0/1,-,-,-/B13215 (M)
    UNCLASSIFIED = "UNCLASSIFIED"


EXPECTED_UNITS_BY_KIND: dict[Dext3rVariableKind, frozenset[str]] = {
    Dext3rVariableKind.DISCHARGE_DAILY: frozenset({"m**3/s", "m3/s", "mc/s"}),
    Dext3rVariableKind.PRECIPITATION_DAILY: frozenset({"kg/m**2", "kg/m2", "mm"}),
    Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE: frozenset({"m"}),
}


@dataclass(frozen=True)
class Dext3rSeriesAudit:
    """Immutable audit output for a single Dext3r CSV extract."""

    file_name: str
    recognized_schema_columns: dict[str, str | None]
    station_ids_observed: tuple[str, ...]
    networks_observed: tuple[str, ...]
    variable_kind: Dext3rVariableKind
    units_observed: tuple[str, ...]
    matched_secchia_catalog_ids: tuple[str, ...]
    unmatched_station_ids: tuple[str, ...]
    total_rows_parsed: int
    out_of_window_rows_count: int
    duplicate_dates_count: int
    numeric_zero_days_in_window: int
    missing_sentinel_or_null_rows_in_window: int
    unvalidated_flag_days_in_window: int
    validated_flag_days_in_window: int
    quality_flag_counts: dict[str, int]
    gap_metrics_2004_2025: dict[str, Any]
    extreme_and_negative_screening: dict[str, Any]
    lifecycle_status: DatasetLifecycleStatus

    def to_dict(self) -> dict[str, Any]:
        """Serialize audit summary to plain JSON-compatible dictionary."""
        return {
            "file_name": self.file_name,
            "recognized_schema_columns": self.recognized_schema_columns,
            "station_ids_observed": list(self.station_ids_observed),
            "networks_observed": list(self.networks_observed),
            "variable_kind": self.variable_kind.value,
            "units_observed": list(self.units_observed),
            "matched_secchia_catalog_ids": list(self.matched_secchia_catalog_ids),
            "unmatched_station_ids": list(self.unmatched_station_ids),
            "total_rows_parsed": self.total_rows_parsed,
            "out_of_window_rows_count": self.out_of_window_rows_count,
            "duplicate_dates_count": self.duplicate_dates_count,
            "numeric_zero_days_in_window": self.numeric_zero_days_in_window,
            "missing_sentinel_or_null_rows_in_window": self.missing_sentinel_or_null_rows_in_window,
            "unvalidated_flag_days_in_window": self.unvalidated_flag_days_in_window,
            "validated_flag_days_in_window": self.validated_flag_days_in_window,
            "quality_flag_counts": self.quality_flag_counts,
            "gap_metrics_2004_2025": self.gap_metrics_2004_2025,
            "extreme_and_negative_screening": self.extreme_and_negative_screening,
            "four_axis_lifecycle_status": self.lifecycle_status.to_dict(),
        }


def classify_dext3r_variable(raw_text: str) -> Dext3rVariableKind:
    """Classify an ARPAE Dext3r variable code or header description strictly."""
    low = (raw_text or "").strip().lower()
    if any(tok in low for tok in ("b13226", "portata", "discharge")):
        return Dext3rVariableKind.DISCHARGE_DAILY
    if any(tok in low for tok in ("b13011", "precip", "pioggia", "pluv")):
        return Dext3rVariableKind.PRECIPITATION_DAILY
    if any(tok in low for tok in ("b13215", "livello", "idrometr", "stage")):
        return Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE
    return Dext3rVariableKind.UNCLASSIFIED


def assert_not_water_level_as_discharge(
    kind: Dext3rVariableKind,
    *,
    station_label: str = "",
    documented_rating_curve_ref: str | None = None,
) -> None:
    """Block conversion or use of B13215 water level as discharge unless a documented rating curve exists."""
    if kind == Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE and not (
        documented_rating_curve_ref and documented_rating_curve_ref.strip()
    ):
        raise Dext3rContractError(
            f"Blocked attempt to treat B13215 water level (M) as discharge (M**3/S) "
            f"for {station_label or 'unspecified station'}: documented rating curve required."
        )


def assert_simnpr_and_idrost_not_merged(networks: set[str] | tuple[str, ...]) -> None:
    """Explicit runtime guard blocking unverified merging of simnpr and idrost archives."""
    norm = {n.strip().lower() for n in networks if n and n.strip()}
    if "simnpr" in norm and "idrost" in norm:
        raise Dext3rContractError(
            "Blocked unverified combination of 'simnpr' (automatic telemetry) and 'idrost' "
            "(historical validated archive) precipitation networks in the same series. "
            "Run compare_network_overlap() separately before any harmonization decision."
        )


def load_secchia_target_station_index(
    catalog_path: Path | None = None,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Load Secchia official-watershed target catalog indexed by (station_id, variable_id)."""
    path = catalog_path or DEFAULT_SECCHIA_CATALOG_PATH
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    index: dict[tuple[str, str], dict[str, Any]] = {}
    for section in (
        "discharge_daily_B13226",
        "precipitation_daily_B13011_simnpr",
        "precipitation_daily_B13011_idrost",
        "water_level_B13215_NOT_DISCHARGE",
    ):
        for entry in raw.get(section, []):
            index[(str(entry["station_id"]), str(entry["variable_id"]))] = entry
    return index


def _parse_date_flexible(raw: str) -> date | None:
    s = (raw or "").strip()
    if not s:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(s[:19], fmt).date()
        except ValueError:
            continue
    return None


def _detect_delimiter(header_line: str) -> str:
    if ";" in header_line and header_line.count(";") >= header_line.count(","):
        return ";"
    if "," in header_line:
        return ","
    raise Dext3rContractError(f"Unrecognized CSV delimiter in header: {header_line!r}")


def _pick_column(fieldnames: list[str], candidates: tuple[str, ...]) -> str | None:
    lower_map = {f.strip().lower(): f for f in fieldnames}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    for f in fieldnames:
        fl = f.strip().lower()
        if any(cand in fl for cand in candidates):
            return f
    return None


def audit_dext3r_csv_file(
    csv_path: Path,
    *,
    catalog_index: dict[tuple[str, str], dict[str, Any]] | None = None,
    window_start: date = DEXT3R_WINDOW_START,
    window_end: date = DEXT3R_WINDOW_END,
    require_catalog_match: bool = True,
    is_controlled_test_fixture: bool = False,
    manifest_sha256_verified: bool = False,
) -> Dext3rSeriesAudit:
    """Parse, validate schema/identity/units against catalog, and audit one ARPAE Dext3r CSV."""
    raw_text = csv_path.read_text(encoding="utf-8-sig", errors="replace")
    lines = [ln for ln in raw_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if len(lines) < 2:
        raise Dext3rContractError(f"Dext3r CSV has no data rows: {csv_path.name}")

    delim = _detect_delimiter(lines[0])
    reader = csv.DictReader(lines, delimiter=delim)
    fieldnames = list(reader.fieldnames or [])

    # 1. Explicit schema recognition (all identity & measurement columns required)
    date_col = _pick_column(fieldnames, ("date", "data", "datetime", "reference_time", "reftime", "time"))
    val_col = _pick_column(fieldnames, ("value", "valore", "obs_value", "misura"))
    station_col = _pick_column(fieldnames, ("station_id", "station", "stazione", "id_stazione", "codice"))
    net_col = _pick_column(fieldnames, ("network", "rete"))
    var_col = _pick_column(fieldnames, ("variable", "variabile", "bcode", "parametro"))
    unit_col = _pick_column(fieldnames, ("unit", "unita", "uom"))
    flag_col = _pick_column(fieldnames, ("flag", "quality", "qualita", "qc", "status"))

    missing_required = [
        name
        for name, col in (
            ("date", date_col),
            ("value", val_col),
            ("station_id", station_col),
            ("variable", var_col),
            ("unit", unit_col),
        )
        if col is None
    ]
    if missing_required:
        raise Dext3rContractError(
            f"Unrecognized Dext3r CSV schema in {csv_path.name}: missing required columns "
            f"{missing_required}; observed headers={fieldnames}"
        )

    assert date_col and val_col and station_col and var_col and unit_col

    station_ids: set[str] = set()
    networks: set[str] = set()
    units: set[str] = set()
    raw_var_ids: set[str] = set()
    flag_counts: Counter[str] = Counter()
    date_counts: Counter[date] = Counter()
    observations: list[DailyObservation] = []
    valid_dates: set[date] = set()

    total_rows = 0
    out_of_window_rows = 0
    numeric_zero_days = 0
    missing_rows_in_window = 0
    validated_flag_days = 0
    unvalidated_flag_days = 0

    for row in reader:
        total_rows += 1
        d = _parse_date_flexible(str(row.get(date_col) or ""))
        if d is None:
            raise Dext3rContractError(
                f"Unparseable date {row.get(date_col)!r} at row {total_rows} in {csv_path.name}"
            )

        st = str(row.get(station_col) or "").strip()
        vr = str(row.get(var_col) or "").strip()
        unit_val = str(row.get(unit_col) or "").strip()
        nt = str(row.get(net_col) or "").strip().lower() if net_col else ""
        if not nt and "/" in st:
            nt = st.rsplit("/", 1)[-1].lower()
        flag_val = str(row.get(flag_col) or "").strip() if flag_col else ""

        if st:
            station_ids.add(st)
        if nt:
            networks.add(nt)
        if vr:
            raw_var_ids.add(vr)
        if unit_val:
            units.add(unit_val)

        if not (window_start <= d <= window_end):
            out_of_window_rows += 1
            continue

        date_counts[d] += 1
        flag_counts[flag_val or "<EMPTY>"] += 1

        raw_val = str(row.get(val_col) or "").strip()
        if raw_val.lower() in MISSING_SENTINELS:
            missing_rows_in_window += 1
            observations.append(DailyObservation(obs_date=d, value=None, raw_flag=flag_val, unit=unit_val))
            continue

        try:
            num_val = float(raw_val.replace(",", "."))
        except ValueError as err:
            raise Dext3rContractError(
                f"Non-numeric non-sentinel value {raw_val!r} at date {d.isoformat()} in {csv_path.name}"
            ) from err

        observations.append(DailyObservation(obs_date=d, value=num_val, raw_flag=flag_val, unit=unit_val))
        if d not in valid_dates:
            valid_dates.add(d)
            if num_val == 0.0:
                numeric_zero_days += 1
            if flag_val.upper() in VALIDATED_FLAGS:
                validated_flag_days += 1
            else:
                unvalidated_flag_days += 1

    # 2. Enforce unique variable & unit consistency and non-merging of simnpr/idrost
    assert_simnpr_and_idrost_not_merged(networks)
    if not station_ids or not raw_var_ids or not units:
        raise Dext3rContractError(
            f"Incomplete identity metadata in {csv_path.name}: "
            f"stations={station_ids}, variables={raw_var_ids}, units={units}"
        )

    classified_kinds = {classify_dext3r_variable(v) for v in raw_var_ids}
    if len(classified_kinds) != 1 or Dext3rVariableKind.UNCLASSIFIED in classified_kinds:
        raise Dext3rContractError(
            f"Ambiguous or unclassified Dext3r variable(s) in {csv_path.name}: "
            f"raw_var_ids={sorted(raw_var_ids)}, classified={[k.value for k in classified_kinds]}"
        )
    var_kind = next(iter(classified_kinds))

    # Strict variable-to-unit parity check (prevents B13215 M disguised as M**3/S or vice versa)
    allowed_units = EXPECTED_UNITS_BY_KIND[var_kind]
    norm_units = {u.lower() for u in units}
    if not norm_units.issubset(allowed_units):
        raise Dext3rContractError(
            f"Unit mismatch in {csv_path.name}: variable_kind={var_kind.value} expects units in "
            f"{sorted(allowed_units)}, got {sorted(units)}."
        )

    # 3. Cross-check against Secchia official-watershed target catalog
    idx = catalog_index if catalog_index is not None else load_secchia_target_station_index()
    catalog_station_ids = {sid for (sid, _vid) in idx}
    matched: list[str] = []
    unmatched: list[str] = []

    for sid in sorted(station_ids):
        if sid not in catalog_station_ids:
            unmatched.append(sid)
            continue
        # Verify at least one (sid, var_id) pair matches the declared catalog variable & network
        pair_matches = [
            entry
            for (c_sid, c_vid), entry in idx.items()
            if c_sid == sid and c_vid in raw_var_ids
        ]
        if not pair_matches:
            raise Dext3rContractError(
                f"Series mismatch in {csv_path.name}: station {sid!r} exists in Secchia catalog "
                f"but NOT for declared variable(s) {sorted(raw_var_ids)}."
            )
        for entry in pair_matches:
            if networks and str(entry["network"]).lower() not in networks:
                raise Dext3rContractError(
                    f"Network mismatch in {csv_path.name}: catalog expects {entry['network']!r} "
                    f"for {sid!r}, got {sorted(networks)}."
                )
        matched.append(sid)

    if require_catalog_match and unmatched:
        raise Dext3rContractError(
            f"Rejected CSV {csv_path.name}: station(s) {unmatched} are NOT in the official "
            f"AdBPo Secchia target catalog (external or unregistered station)."
        )

    duplicate_dates_count = sum(1 for c in date_counts.values() if c > 1)
    gap_metrics = compute_daily_gap_metrics(
        valid_dates, window_start=window_start, window_end=window_end
    )
    high_thr = 200.0 if var_kind == Dext3rVariableKind.PRECIPITATION_DAILY else 2000.0
    screening = screen_extreme_daily_values(
        observations,
        high_threshold=high_thr,
        allow_negative=(var_kind == Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE),
    )

    if is_controlled_test_fixture:
        lifecycle = build_controlled_test_lifecycle(
            subject_id=csv_path.name,
            rationale="Linea C controlled Dext3r CSV test fixture (strictly non-empirical).",
        )
    else:
        acq = (
            DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED
            if manifest_sha256_verified
            else DataAcquisitionStatus.PARTIALLY_ACQUIRED
        )
        max_miss = 10.0 if var_kind == Dext3rVariableKind.PRECIPITATION_DAILY else 15.0
        max_gap = 90 if var_kind == Dext3rVariableKind.PRECIPITATION_DAILY else 120
        passes_quant = (
            gap_metrics["missing_pct"] <= max_miss
            and gap_metrics["max_gap_days"] <= max_gap
            and duplicate_dates_count == 0
            and screening["negatives_count"] == 0
        )
        qual = (
            DataQualityStatus.QUANTITATIVELY_AUDITED_ADMISSIBLE
            if passes_quant
            else DataQualityStatus.QUANTITATIVELY_AUDITED_WITH_RESERVATIONS
        )
        lifecycle = DatasetLifecycleStatus(
            subject_id=csv_path.name,
            data_acquisition_status=acq,
            data_quality_status=qual,
            scientific_use_status=ScientificUseStatus.DIAGNOSTIC_AND_INVENTORY_ONLY,
            model_approval_status=ModelApprovalStatus.EMPIRICAL_DIAGNOSTIC_UNAPPROVED,
            scientific_data_or_model_approved_global=False,
            governance_rationale=(
                "Quantitative coverage and schema audit only; metrological station history "
                "and rating-curve validation remain required before scientific calibration."
            ),
        )

    return Dext3rSeriesAudit(
        file_name=csv_path.name,
        recognized_schema_columns={
            "date": date_col,
            "value": val_col,
            "station_id": station_col,
            "network": net_col,
            "variable": var_col,
            "unit": unit_col,
            "flag": flag_col,
        },
        station_ids_observed=tuple(sorted(station_ids)),
        networks_observed=tuple(sorted(networks)),
        variable_kind=var_kind,
        units_observed=tuple(sorted(units)),
        matched_secchia_catalog_ids=tuple(matched),
        unmatched_station_ids=tuple(unmatched),
        total_rows_parsed=total_rows,
        out_of_window_rows_count=out_of_window_rows,
        duplicate_dates_count=duplicate_dates_count,
        numeric_zero_days_in_window=numeric_zero_days,
        missing_sentinel_or_null_rows_in_window=missing_rows_in_window,
        unvalidated_flag_days_in_window=unvalidated_flag_days,
        validated_flag_days_in_window=validated_flag_days,
        quality_flag_counts=dict(flag_counts),
        gap_metrics_2004_2025=gap_metrics,
        extreme_and_negative_screening=screening,
        lifecycle_status=lifecycle,
    )
