"""Production ARPAE Dext3r ingestion & audit adapter for Gate 1.2 Linea B2 (Secchia ITB).

Architecture strictly separates two layers for real ARPAE Dext3r exports:
  Layer 1 — Structural Parser (`parse_dext3r_multiblock_text`, `parse_dext3r_multiblock_csv`):
    Enforces the empirical 4-block ARPAE-SIMC Dext3r daily single-station single-variable CSV
    contract with ZERO silent fallbacks and explicit error taxonomy:
      - `Dext3rUnsupportedFormatError`: well-formed exports outside the current daily single-station
        single-variable scope (multi-station, multi-variable, sub-daily/multi-day intervals,
        unrecognized/future header schema version);
      - `Dext3rMalformedFileError`: empty, truncated, corrupted, non-UTC, non-finite (`NaN`/`Inf`),
        out-of-range coordinate/elevation, inconsistent cross-block, duplicate, or out-of-order files.
    Preserves the decoded CSV cell string verbatim in `Dext3rRawRecord.raw_value_text` (no `.strip()`),
    while byte-for-byte raw immutability is guaranteed by the untouched original file and its SHA-256.

  Layer 2 — Semantic Validator & Catalog Reconciler (`validate_and_audit_dext3r_multiblock_csv`,
  `audit_dext3r_multiblock_csv_file`):
    - Reconciles `(station_name, network, basin, coordinates, elevation, variable_name, unit)` uniquely
      against `config/gate12_secchia_dext3r_target_catalog.yaml` (resolving catalog `station_id` and
      BUFR `variable_id`, which Dext3r does not echo inside the CSV);
    - Grants `DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED` ONLY from an unforgeable
      `VerifiedDext3rProvenance` evidence object produced by `verify_csv_against_manifest()` after
      computing on-disk SHA-256 and byte size (strictly separating CSV verification, optional parent
      ZIP verification, and `parent_archive_sha256` link verification);
    - Enforces mandatory duplicate-date rejection, mandatory chronological ordering,
      `window_start <= window_end`, `B13215` water-level guard, and `simnpr`/`idrost` non-merging;
    - Excludes incomplete years (`< 95%` completeness) from Pettitt annual screening and records
      all excluded years explicitly;
    - Separates `temporal_coverage_status`, `anomaly_screening_status`, and
      `metrological_validation_status` so high temporal coverage is never confused with metrological
      or scientific approval (`scientific_data_or_model_approved_global = False`).
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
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
    pettitt_change_point_screening,
    screen_extreme_daily_values,
)

DEFAULT_SECCHIA_CATALOG_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "gate12_secchia_dext3r_target_catalog.yaml"
)

DEXT3R_WINDOW_START = date(2004, 1, 1)
DEXT3R_WINDOW_END = date(2025, 12, 31)

MISSING_SENTINELS = frozenset({"", "-", "na", "nan", "null", "none", "@", "-9999", "-999", "-777"})
VALIDATED_FLAGS = frozenset({"V", "VALIDATO"})

EXPECTED_DEXT3R_PROVIDER = "Arpae-SIMC"
EXPECTED_DEXT3R_TIME_HEADERS = ("Inizio validità (UTC)", "Fine validità (UTC)")
EXPECTED_DEXT3R_STATION_HEADERS = (
    "Nome della stazione",
    "Rete di misura",
    "Comune",
    "Provincia",
    "Regione",
    "Nazione",
    "Altezza (Metri sul livello del mare)",
    "Longitudine (Gradi Centesimali)",
    "Latitudine (Gradi Centesimali)",
    "Bacino",
)
EXPECTED_DEXT3R_VARIABLE_HEADERS = (
    "Nome della variabile",
    "Unita' di misura",
)

MIN_ELEVATION_M = -500.0
MAX_ELEVATION_M = 9000.0
PETTITT_MIN_YEAR_COMPLETENESS_PCT = 95.0

_HEADER_VAR_UNIT_RE = re.compile(r"^(?P<name>.+?)\s*\((?P<unit>[^()]+)\)$")
_PROVENANCE_VERIFICATION_TOKEN = object()


class Dext3rContractError(ValueError):
    """Base error for ARPAE Dext3r schema, catalog, variable, unit, provenance, or network contracts."""


class Dext3rUnsupportedFormatError(Dext3rContractError):
    """Raised for well-formed Dext3r exports outside the supported daily 1-station 1-variable contract."""


class Dext3rMalformedFileError(Dext3rContractError):
    """Raised for empty, truncated, corrupted, non-finite, inconsistent, duplicate, or unordered files."""


class Dext3rVariableKind(str, Enum):
    """Strict classification of ARPAE Dext3r hydrometeorological variables."""

    DISCHARGE_DAILY = "DISCHARGE_DAILY"  # 0,0,86400/1,-,-,-/B13226 (M**3/S)
    PRECIPITATION_DAILY = "PRECIPITATION_DAILY"  # 1,0,86400/1,-,-,-/B13011 (KG/M**2)
    WATER_LEVEL_NOT_DISCHARGE = "WATER_LEVEL_NOT_DISCHARGE"  # 254,0,0/1,-,-,-/B13215 (M)
    UNCLASSIFIED = "UNCLASSIFIED"


class Dext3rCoverageVerdict(str, Enum):
    """Window-scoped temporal coverage status (strictly distinct from anomaly/metrological status)."""

    QUANTITATIVE_COVERAGE_ADMISSIBLE = "QUANTITATIVE_COVERAGE_ADMISSIBLE"
    QUANTITATIVE_COVERAGE_WITH_RESERVATIONS = "QUANTITATIVE_COVERAGE_WITH_RESERVATIONS"
    INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW = (
        "INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW"
    )


class Dext3rAnomalyScreeningStatus(str, Enum):
    """Separate anomaly screening status (never conflated with temporal coverage or approval)."""

    REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES = (
        "REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES"
    )
    NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED_QUALITY_FLAGS_ABSENT = (
        "NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED_QUALITY_FLAGS_ABSENT"
    )


class Dext3rMetrologicalValidationStatus(str, Enum):
    """Metrological validation state (cannot be promoted by parser or quantitative checks alone)."""

    PENDING_STATION_HISTORY_AND_METROLOGICAL_AUDIT = (
        "PENDING_STATION_HISTORY_AND_METROLOGICAL_AUDIT"
    )


EXPECTED_UNITS_BY_KIND: dict[Dext3rVariableKind, frozenset[str]] = {
    Dext3rVariableKind.DISCHARGE_DAILY: frozenset({"m**3/s", "m3/s", "mc/s"}),
    Dext3rVariableKind.PRECIPITATION_DAILY: frozenset({"kg/m**2", "kg/m2", "mm"}),
    Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE: frozenset({"m"}),
}

CATALOG_SECTION_BY_KIND: dict[Dext3rVariableKind, tuple[str, ...]] = {
    Dext3rVariableKind.DISCHARGE_DAILY: ("discharge_daily_B13226",),
    Dext3rVariableKind.PRECIPITATION_DAILY: (
        "precipitation_daily_B13011_simnpr",
        "precipitation_daily_B13011_idrost",
    ),
    Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE: ("water_level_B13215_NOT_DISCHARGE",),
}


@dataclass(frozen=True)
class Dext3rStationMetadata:
    """Block 3 station metadata extracted from an ARPAE Dext3r multi-block CSV."""

    station_name: str
    network: str
    comune: str
    provincia: str
    regione: str
    nazione: str
    elevation_m: float
    lon_wgs84: float
    lat_wgs84: float
    basin: str


@dataclass(frozen=True)
class Dext3rVariableMetadata:
    """Block 4 variable metadata extracted from an ARPAE Dext3r multi-block CSV."""

    variable_name: str
    unit: str


@dataclass(frozen=True)
class Dext3rRawRecord:
    """Single immutable daily UTC record parsed from Block 2 (zero interpolation).

    `raw_value_text` preserves the decoded CSV cell string verbatim without stripping whitespace;
    byte-for-byte immutability of the original file is guaranteed by the raw file and its SHA-256.
    """

    obs_date: date
    start_utc: datetime
    end_utc: datetime
    value: float | None  # None strictly represents an empty/whitespace-only cell, NEVER 0.0
    raw_value_text: str


@dataclass(frozen=True)
class ParsedDext3rMultiBlockCsv:
    """Pure structural parse result of a 4-block ARPAE Dext3r CSV (Layer 1 output)."""

    source_name: str
    provider: str
    preamble_station_name: str
    header_columns: tuple[str, str, str]
    header_variable_name: str
    header_unit: str
    quality_flag_column_present: bool
    station_metadata: Dext3rStationMetadata
    variable_metadata: Dext3rVariableMetadata
    records: tuple[Dext3rRawRecord, ...]


@dataclass(frozen=True)
class VerifiedDext3rProvenance:
    """Unforgeable on-disk SHA-256 verification evidence minted ONLY by `verify_csv_against_manifest`.

    Distinguishes three separate verification states:
      1. `csv_verified_against_manifest`: CSV binary verified against its own `.manifest.json`;
      2. `parent_zip_verified_against_manifest`: parent ZIP binary verified against its own
         `.manifest.json` (`None` if parent ZIP was not verified in this call);
      3. `parent_archive_sha256_link_verified`: verified equality between on-disk parent ZIP SHA-256
         and `parent_archive_sha256` declared in the CSV manifest (`None` if parent ZIP was not
         verified in this call).
    """

    csv_verified_against_manifest: bool
    computed_csv_sha256: str
    manifest_csv_sha256: str
    actual_csv_size_bytes: int
    csv_manifest_path: str
    parent_zip_verified_against_manifest: bool | None
    parent_archive_sha256_link_verified: bool | None
    computed_parent_zip_sha256: str | None
    parent_zip_manifest_path: str | None
    _token: object

    def __post_init__(self) -> None:
        if self._token is not _PROVENANCE_VERIFICATION_TOKEN:
            raise Dext3rContractError(
                "VerifiedDext3rProvenance cannot be constructed directly by callers; "
                "obtain it exclusively via verify_csv_against_manifest()."
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize verification evidence without exposing the private minting token."""
        return {
            "csv_verified_against_manifest": self.csv_verified_against_manifest,
            "computed_csv_sha256": self.computed_csv_sha256,
            "manifest_csv_sha256": self.manifest_csv_sha256,
            "actual_csv_size_bytes": self.actual_csv_size_bytes,
            "csv_manifest_path": self.csv_manifest_path,
            "parent_zip_verified_against_manifest": self.parent_zip_verified_against_manifest,
            "parent_archive_sha256_link_verified": self.parent_archive_sha256_link_verified,
            "computed_parent_zip_sha256": self.computed_parent_zip_sha256,
            "parent_zip_manifest_path": self.parent_zip_manifest_path,
        }


@dataclass(frozen=True)
class Dext3rMultiBlockAudit:
    """Semantic validation & quantitative audit result for one real ARPAE Dext3r CSV (Layer 2 output)."""

    file_name: str
    provider: str
    matched_catalog_station_id: str
    matched_catalog_variable_id: str
    station_name: str
    network: str
    basin: str
    elevation_m: float
    coords_wgs84: tuple[float, float]
    variable_name: str
    variable_kind: Dext3rVariableKind
    unit: str
    quality_flag_column_present: bool
    window_start: date
    window_end: date
    total_rows_parsed: int
    out_of_window_rows_count: int
    out_of_window_dates: tuple[str, ...]
    in_window_rows_count: int
    valid_numeric_days_in_window: int
    explicit_empty_days_in_window: int
    omitted_calendar_days_in_window: int
    numeric_zero_days_in_window: int
    duplicate_dates_count: int
    validated_flag_days_in_window: int
    days_without_quality_flag_in_window: int
    gap_metrics: dict[str, Any]
    summary_stats: dict[str, float | None]
    extreme_and_negative_screening: dict[str, Any]
    annual_completeness: dict[int, dict[str, Any]]
    pettitt_screening: dict[str, Any]
    temporal_coverage_status: Dext3rCoverageVerdict
    anomaly_screening_status: Dext3rAnomalyScreeningStatus
    metrological_validation_status: Dext3rMetrologicalValidationStatus
    sha256_verification: dict[str, Any]
    normalized_window_observations: tuple[DailyObservation, ...]
    lifecycle_status: DatasetLifecycleStatus

    @property
    def coverage_verdict(self) -> Dext3rCoverageVerdict:
        """Backward-compatible alias for `temporal_coverage_status`."""
        return self.temporal_coverage_status

    def to_dict(self) -> dict[str, Any]:
        """Serialize audit result to plain JSON-compatible dictionary."""
        return {
            "file_name": self.file_name,
            "provider": self.provider,
            "matched_catalog_station_id": self.matched_catalog_station_id,
            "matched_catalog_variable_id": self.matched_catalog_variable_id,
            "station_name": self.station_name,
            "network": self.network,
            "basin": self.basin,
            "elevation_m": self.elevation_m,
            "coords_wgs84": list(self.coords_wgs84),
            "variable_name": self.variable_name,
            "variable_kind": self.variable_kind.value,
            "unit": self.unit,
            "quality_flag_column_present": self.quality_flag_column_present,
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "total_rows_parsed": self.total_rows_parsed,
            "out_of_window_rows_count": self.out_of_window_rows_count,
            "out_of_window_dates": list(self.out_of_window_dates),
            "in_window_rows_count": self.in_window_rows_count,
            "valid_numeric_days_in_window": self.valid_numeric_days_in_window,
            "explicit_empty_days_in_window": self.explicit_empty_days_in_window,
            "omitted_calendar_days_in_window": self.omitted_calendar_days_in_window,
            "numeric_zero_days_in_window": self.numeric_zero_days_in_window,
            "duplicate_dates_count": self.duplicate_dates_count,
            "validated_flag_days_in_window": self.validated_flag_days_in_window,
            "days_without_quality_flag_in_window": self.days_without_quality_flag_in_window,
            "gap_metrics": self.gap_metrics,
            "summary_stats": self.summary_stats,
            "extreme_and_negative_screening": self.extreme_and_negative_screening,
            "annual_completeness": self.annual_completeness,
            "pettitt_screening": self.pettitt_screening,
            "temporal_coverage_status": self.temporal_coverage_status.value,
            "anomaly_screening_status": self.anomaly_screening_status.value,
            "metrological_validation_status": self.metrological_validation_status.value,
            "sha256_verification": self.sha256_verification,
            "four_axis_lifecycle_status": self.lifecycle_status.to_dict(),
        }


@dataclass(frozen=True)
class Dext3rSeriesAudit:
    """Immutable audit output for a single flat-table Dext3r CSV extract (legacy controlled fixtures)."""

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
    """Classify an ARPAE Dext3r variable code or official Italian label strictly."""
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


def _load_secchia_catalog_raw(catalog_path: Path | None = None) -> dict[str, Any]:
    path = catalog_path or DEFAULT_SECCHIA_CATALOG_PATH
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _verify_single_binary_against_manifest(
    binary_path: Path, manifest_path: Path, *, label: str
) -> tuple[str, int, dict[str, Any]]:
    if not binary_path.is_file():
        raise Dext3rContractError(f"{label} file not found for SHA-256 verification: {binary_path}")
    if not manifest_path.is_file():
        raise Dext3rContractError(f"{label} manifest file not found for SHA-256 verification: {manifest_path}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise Dext3rMalformedFileError(
            f"Unreadable or malformed {label} manifest JSON {manifest_path.name}: {err}"
        ) from err

    if not isinstance(manifest, dict):
        raise Dext3rMalformedFileError(f"{label} manifest {manifest_path.name} must be a JSON object.")

    declared_sha = str(manifest.get("sha256") or "").strip().lower()
    if len(declared_sha) != 64:
        raise Dext3rMalformedFileError(
            f"{label} manifest {manifest_path.name} is missing a valid 64-hex sha256 field."
        )

    raw_bytes = binary_path.read_bytes()
    computed_sha = hashlib.sha256(raw_bytes).hexdigest()
    actual_size = len(raw_bytes)

    if computed_sha != declared_sha:
        raise Dext3rContractError(
            f"{label} SHA-256 mismatch for {binary_path.name} against {manifest_path.name}: "
            f"computed={computed_sha} vs manifest={declared_sha}."
        )

    declared_size = manifest.get("size_bytes")
    if declared_size is not None and int(declared_size) != actual_size:
        raise Dext3rContractError(
            f"{label} byte-size mismatch for {binary_path.name} against {manifest_path.name}: "
            f"actual={actual_size} vs manifest={declared_size}."
        )

    declared_fname = manifest.get("original_filename")
    if declared_fname is not None and str(declared_fname) != binary_path.name:
        raise Dext3rContractError(
            f"{label} filename mismatch for {binary_path.name} against {manifest_path.name}: "
            f"expected {declared_fname!r}."
        )

    return computed_sha, actual_size, manifest


def verify_csv_against_manifest(
    csv_path: Path,
    manifest_path: Path,
    *,
    parent_zip_path: Path | None = None,
    parent_zip_manifest_path: Path | None = None,
) -> VerifiedDext3rProvenance:
    """Compute on-disk SHA-256/size of `csv_path` against `manifest_path` (and optionally parent ZIP).

    Parent ZIP verification fields remain `None` unless BOTH `parent_zip_path` and
    `parent_zip_manifest_path` are explicitly provided and verified on disk.
    """
    if (parent_zip_path is None) != (parent_zip_manifest_path is None):
        raise Dext3rContractError(
            "Both parent_zip_path and parent_zip_manifest_path must be provided together "
            "to verify the parent ZIP archive."
        )

    csv_sha, csv_size, csv_manifest = _verify_single_binary_against_manifest(
        csv_path, manifest_path, label="CSV"
    )

    parent_zip_verified: bool | None = None
    parent_link_verified: bool | None = None
    computed_zip_sha: str | None = None
    zip_manifest_str: str | None = None

    if parent_zip_path is not None and parent_zip_manifest_path is not None:
        zip_sha, _zip_size, zip_manifest = _verify_single_binary_against_manifest(
            parent_zip_path, parent_zip_manifest_path, label="Parent ZIP"
        )
        declared_parent_sha = str(csv_manifest.get("parent_archive_sha256") or "").strip().lower()
        if len(declared_parent_sha) != 64:
            raise Dext3rMalformedFileError(
                f"CSV manifest {manifest_path.name} is missing a valid 64-hex parent_archive_sha256."
            )
        if zip_sha != declared_parent_sha or str(zip_manifest["sha256"]).lower() != declared_parent_sha:
            raise Dext3rContractError(
                f"Parent archive SHA-256 link mismatch between {parent_zip_path.name} ({zip_sha}) "
                f"and CSV manifest {manifest_path.name} parent_archive_sha256 ({declared_parent_sha})."
            )
        declared_parent_name = csv_manifest.get("parent_archive_filename")
        if declared_parent_name is not None and str(declared_parent_name) != parent_zip_path.name:
            raise Dext3rContractError(
                f"Parent archive filename mismatch: CSV manifest declares {declared_parent_name!r}, "
                f"got {parent_zip_path.name!r}."
            )
        parent_zip_verified = True
        parent_link_verified = True
        computed_zip_sha = zip_sha
        zip_manifest_str = str(parent_zip_manifest_path)

    return VerifiedDext3rProvenance(
        csv_verified_against_manifest=True,
        computed_csv_sha256=csv_sha,
        manifest_csv_sha256=str(csv_manifest["sha256"]).lower(),
        actual_csv_size_bytes=csv_size,
        csv_manifest_path=str(manifest_path),
        parent_zip_verified_against_manifest=parent_zip_verified,
        parent_archive_sha256_link_verified=parent_link_verified,
        computed_parent_zip_sha256=computed_zip_sha,
        parent_zip_manifest_path=zip_manifest_str,
        _token=_PROVENANCE_VERIFICATION_TOKEN,
    )


# ---------------------------------------------------------------------------
# Layer 1 — Pure Structural Parser for real 4-block ARPAE Dext3r CSVs
# ---------------------------------------------------------------------------


def _parse_utc_timestamp(raw: str, *, line_no: int, source_name: str) -> datetime:
    s = (raw or "").strip()
    if not s:
        raise Dext3rMalformedFileError(f"Empty UTC timestamp at line {line_no} in {source_name}")
    try:
        parsed = datetime.fromisoformat(s)
    except ValueError as err:
        raise Dext3rMalformedFileError(
            f"Unparseable ISO UTC timestamp {raw!r} at line {line_no} in {source_name}"
        ) from err
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise Dext3rMalformedFileError(
            f"Timestamp {raw!r} at line {line_no} in {source_name} is not explicit UTC (+00:00)."
        )
    return parsed


def _parse_finite_float(raw: str, *, field_label: str, line_no: int, source_name: str) -> float:
    try:
        val = float(raw)
    except ValueError as err:
        raise Dext3rMalformedFileError(
            f"Non-numeric {field_label} {raw!r} at line {line_no} in {source_name}."
        ) from err
    if not math.isfinite(val):
        raise Dext3rMalformedFileError(
            f"Non-finite {field_label} {raw!r} at line {line_no} in {source_name}."
        )
    return val


def _parse_csv_line(raw_line: str) -> list[str]:
    return next(csv.reader([raw_line], delimiter=","))


def _split_non_empty_blocks(lines: list[str]) -> list[list[tuple[int, str]]]:
    """Split lines into contiguous non-empty blocks preserving 1-based line numbers."""
    blocks: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    for idx, ln in enumerate(lines, start=1):
        if ln.strip() == "":
            if current:
                blocks.append(current)
                current = []
        else:
            current.append((idx, ln))
    if current:
        blocks.append(current)
    return blocks


def parse_dext3r_multiblock_text(
    raw_text: str,
    *,
    source_name: str = "<memory>",
) -> ParsedDext3rMultiBlockCsv:
    """Strictly parse the real 4-block ARPAE Dext3r daily 1-station 1-variable CSV format.

    Contract scope limitation: lines are split with `splitlines()` and parsed line-by-line via
    `csv.reader`; quoted CSV fields containing embedded newlines are outside the supported format
    and fail closed as `Dext3rMalformedFileError`.

    Raises:
      - `Dext3rUnsupportedFormatError` for well-formed exports outside the supported scope
        (multi-station, multi-variable, sub-daily/multi-day intervals, unrecognized header version);
      - `Dext3rMalformedFileError` for empty, truncated, corrupted, non-finite, non-UTC, or
        cross-block inconsistent files.
    """
    if not raw_text or not raw_text.strip():
        raise Dext3rMalformedFileError(f"Empty Dext3r CSV input: {source_name}")

    lines = raw_text.splitlines()
    blocks = _split_non_empty_blocks(lines)
    if len(blocks) != 4:
        raise Dext3rMalformedFileError(
            f"Malformed Dext3r multi-block structure in {source_name}: expected exactly 4 non-empty "
            f"sections (provider preamble, time-series block, station metadata block, variable metadata "
            f"block), found {len(blocks)}."
        )

    # --- Block 1: Provider preamble ---
    prov_block = blocks[0]
    if len(prov_block) != 1 or prov_block[0][1].strip() != EXPECTED_DEXT3R_PROVIDER:
        raise Dext3rMalformedFileError(
            f"Missing or invalid ARPAE provider preamble in {source_name}: "
            f"expected {EXPECTED_DEXT3R_PROVIDER!r}, got {[ln for _, ln in prov_block]!r}."
        )
    provider = prov_block[0][1].strip()

    # --- Block 2: Station title + Data header + Daily UTC observations ---
    ts_block = blocks[1]
    if len(ts_block) < 3:
        raise Dext3rMalformedFileError(
            f"Incomplete Dext3r time-series section in {source_name}: expected station title, "
            f"column header, and at least 1 data row; found {len(ts_block)} lines."
        )

    preamble_station_name = ts_block[0][1].strip()
    if not preamble_station_name or "," in preamble_station_name:
        raise Dext3rMalformedFileError(
            f"Invalid station preamble title {preamble_station_name!r} in {source_name}."
        )

    header_line_no, header_raw = ts_block[1]
    header_cols = _parse_csv_line(header_raw)
    if len(header_cols) < 3:
        raise Dext3rMalformedFileError(
            f"Malformed Dext3r data header at line {header_line_no} of {source_name}: "
            f"expected 3 columns, got {len(header_cols)} ({header_cols!r})."
        )
    if tuple(c.strip() for c in header_cols[:2]) != EXPECTED_DEXT3R_TIME_HEADERS:
        raise Dext3rUnsupportedFormatError(
            f"Unsupported or unrecognized Dext3r time-series header version at line {header_line_no} "
            f"of {source_name}: expected {EXPECTED_DEXT3R_TIME_HEADERS!r}, got {tuple(header_cols[:2])!r}."
        )
    if len(header_cols) > 3:
        raise Dext3rUnsupportedFormatError(
            f"Unsupported multi-variable Dext3r export at line {header_line_no} of {source_name}: "
            f"found {len(header_cols) - 2} variable columns ({header_cols[2:]!r}); "
            f"only single-variable daily exports are supported."
        )

    var_col_header = header_cols[2].strip()
    var_match = _HEADER_VAR_UNIT_RE.match(var_col_header)
    if not var_match:
        raise Dext3rMalformedFileError(
            f"Malformed Dext3r value column header {var_col_header!r} at line {header_line_no} "
            f"of {source_name}: expected '<Variable Name> (<Unit>)'."
        )
    header_var_name = var_match.group("name").strip()
    header_unit = var_match.group("unit").strip()

    records: list[Dext3rRawRecord] = []
    for line_no, raw_row in ts_block[2:]:
        cols = _parse_csv_line(raw_row)
        if len(cols) != 3:
            raise Dext3rMalformedFileError(
                f"Malformed data row at line {line_no} in {source_name}: expected 3 columns, "
                f"got {len(cols)} ({cols!r})."
            )
        start_dt = _parse_utc_timestamp(cols[0], line_no=line_no, source_name=source_name)
        end_dt = _parse_utc_timestamp(cols[1], line_no=line_no, source_name=source_name)
        duration = end_dt - start_dt
        if duration <= timedelta(0):
            raise Dext3rMalformedFileError(
                f"Non-positive UTC interval at line {line_no} in {source_name}: "
                f"{cols[0]!r} -> {cols[1]!r} (duration={duration})."
            )
        if duration != timedelta(days=1):
            raise Dext3rUnsupportedFormatError(
                f"Unsupported non-daily Dext3r interval at line {line_no} in {source_name}: "
                f"{cols[0]!r} -> {cols[1]!r} (duration={duration}; only 24h daily intervals supported)."
            )
        if (start_dt.hour, start_dt.minute, start_dt.second, start_dt.microsecond) != (0, 0, 0, 0) or (
            end_dt.hour,
            end_dt.minute,
            end_dt.second,
            end_dt.microsecond,
        ) != (0, 0, 0, 0):
            raise Dext3rUnsupportedFormatError(
                f"Unsupported non-midnight daily UTC boundary at line {line_no} in {source_name}: "
                f"{cols[0]!r} -> {cols[1]!r} (expected 00:00:00+00:00)."
            )

        # Preserve decoded cell string verbatim; use separate stripped variable for parsing
        raw_cell_text = cols[2]
        val_stripped = raw_cell_text.strip()
        if val_stripped == "":
            val: float | None = None
        else:
            val = _parse_finite_float(
                val_stripped,
                field_label="observation value",
                line_no=line_no,
                source_name=source_name,
            )
        records.append(
            Dext3rRawRecord(
                obs_date=start_dt.date(),
                start_utc=start_dt,
                end_utc=end_dt,
                value=val,
                raw_value_text=raw_cell_text,
            )
        )

    # --- Block 3: Trailing station metadata ---
    st_block = blocks[2]
    if len(st_block) < 2:
        raise Dext3rMalformedFileError(
            f"Truncated trailing station metadata block in {source_name}: expected header + 1 station "
            f"row, got {len(st_block)} line(s)."
        )
    st_header = tuple(c.strip() for c in _parse_csv_line(st_block[0][1]))
    if st_header != EXPECTED_DEXT3R_STATION_HEADERS:
        raise Dext3rUnsupportedFormatError(
            f"Unsupported trailing station metadata header schema in {source_name}: "
            f"expected {EXPECTED_DEXT3R_STATION_HEADERS!r}, got {st_header!r}."
        )
    if len(st_block) > 2:
        raise Dext3rUnsupportedFormatError(
            f"Unsupported multi-station Dext3r export in {source_name}: found {len(st_block) - 1} "
            f"stations in trailing metadata block; only single-station exports are supported."
        )
    st_line_no = st_block[1][0]
    st_row = [c.strip() for c in _parse_csv_line(st_block[1][1])]
    if len(st_row) != len(EXPECTED_DEXT3R_STATION_HEADERS):
        raise Dext3rMalformedFileError(
            f"Malformed trailing station metadata row at line {st_line_no} in {source_name}: "
            f"expected {len(EXPECTED_DEXT3R_STATION_HEADERS)} fields, got {len(st_row)}."
        )
    elev_m = _parse_finite_float(st_row[6], field_label="elevation_m", line_no=st_line_no, source_name=source_name)
    lon_deg = _parse_finite_float(st_row[7], field_label="lon_wgs84", line_no=st_line_no, source_name=source_name)
    lat_deg = _parse_finite_float(st_row[8], field_label="lat_wgs84", line_no=st_line_no, source_name=source_name)

    if not (-180.0 <= lon_deg <= 180.0):
        raise Dext3rMalformedFileError(
            f"Out-of-range longitude {lon_deg} at line {st_line_no} in {source_name} (expected [-180, 180])."
        )
    if not (-90.0 <= lat_deg <= 90.0):
        raise Dext3rMalformedFileError(
            f"Out-of-range latitude {lat_deg} at line {st_line_no} in {source_name} (expected [-90, 90])."
        )
    if not (MIN_ELEVATION_M <= elev_m <= MAX_ELEVATION_M):
        raise Dext3rMalformedFileError(
            f"Out-of-range elevation {elev_m} m at line {st_line_no} in {source_name} "
            f"(expected [{MIN_ELEVATION_M}, {MAX_ELEVATION_M}])."
        )

    station_meta = Dext3rStationMetadata(
        station_name=st_row[0],
        network=st_row[1].lower(),
        comune=st_row[2],
        provincia=st_row[3],
        regione=st_row[4],
        nazione=st_row[5],
        elevation_m=elev_m,
        lon_wgs84=lon_deg,
        lat_wgs84=lat_deg,
        basin=st_row[9],
    )
    if not station_meta.station_name or not station_meta.network or not station_meta.basin:
        raise Dext3rMalformedFileError(
            f"Incomplete station metadata in {source_name}: {station_meta!r}."
        )

    # --- Block 4: Trailing variable metadata ---
    var_block = blocks[3]
    if len(var_block) < 2:
        raise Dext3rMalformedFileError(
            f"Truncated trailing variable metadata block in {source_name}: expected header + 1 variable "
            f"row, got {len(var_block)} line(s)."
        )
    var_header = tuple(c.strip() for c in _parse_csv_line(var_block[0][1]))
    if var_header != EXPECTED_DEXT3R_VARIABLE_HEADERS:
        raise Dext3rUnsupportedFormatError(
            f"Unsupported trailing variable metadata header schema in {source_name}: "
            f"expected {EXPECTED_DEXT3R_VARIABLE_HEADERS!r}, got {var_header!r}."
        )
    if len(var_block) > 2:
        raise Dext3rUnsupportedFormatError(
            f"Unsupported multi-variable Dext3r export in {source_name}: found {len(var_block) - 1} "
            f"variables in trailing metadata block; only single-variable exports are supported."
        )
    var_row = [c.strip() for c in _parse_csv_line(var_block[1][1])]
    if len(var_row) != 2 or not var_row[0] or not var_row[1]:
        raise Dext3rMalformedFileError(
            f"Malformed trailing variable metadata row at line {var_block[1][0]} in {source_name}: "
            f"{var_row!r}."
        )
    variable_meta = Dext3rVariableMetadata(variable_name=var_row[0], unit=var_row[1])

    # --- Cross-block internal consistency checks (fail-closed) ---
    if preamble_station_name != station_meta.station_name:
        raise Dext3rMalformedFileError(
            f"Inconsistent station name across blocks in {source_name}: "
            f"preamble={preamble_station_name!r} vs trailing_metadata={station_meta.station_name!r}."
        )
    if header_var_name != variable_meta.variable_name:
        raise Dext3rMalformedFileError(
            f"Inconsistent variable name across blocks in {source_name}: "
            f"header={header_var_name!r} vs trailing_metadata={variable_meta.variable_name!r}."
        )
    if header_unit != variable_meta.unit:
        raise Dext3rMalformedFileError(
            f"Inconsistent unit across blocks in {source_name}: "
            f"header={header_unit!r} vs trailing_metadata={variable_meta.unit!r}."
        )

    return ParsedDext3rMultiBlockCsv(
        source_name=source_name,
        provider=provider,
        preamble_station_name=preamble_station_name,
        header_columns=(header_cols[0].strip(), header_cols[1].strip(), var_col_header),
        header_variable_name=header_var_name,
        header_unit=header_unit,
        quality_flag_column_present=False,
        station_metadata=station_meta,
        variable_metadata=variable_meta,
        records=tuple(records),
    )


def parse_dext3r_multiblock_csv(csv_path: Path) -> ParsedDext3rMultiBlockCsv:
    """Read UTF-8 ARPAE Dext3r CSV from disk without mutating it and run Layer 1 structural parser."""
    raw_text = csv_path.read_text(encoding="utf-8")
    return parse_dext3r_multiblock_text(raw_text, source_name=csv_path.name)


# ---------------------------------------------------------------------------
# Layer 2 — Semantic Validator, Catalog Reconciler & Quantitative Auditor
# ---------------------------------------------------------------------------


def _reconcile_multiblock_with_catalog(
    parsed: ParsedDext3rMultiBlockCsv,
    var_kind: Dext3rVariableKind,
    *,
    catalog_raw: dict[str, Any],
    coord_tol_deg: float = 1e-4,
    elev_tol_m: float = 0.5,
) -> dict[str, Any]:
    """Reconcile parsed Dext3r station/network/variable/unit/coords uniquely against Secchia catalog."""
    st = parsed.station_metadata
    vm = parsed.variable_metadata
    sections = CATALOG_SECTION_BY_KIND.get(var_kind, ())

    matches: list[dict[str, Any]] = []
    for sec in sections:
        for entry in catalog_raw.get(sec, []):
            if str(entry.get("station_name", "")).strip() != st.station_name:
                continue
            if str(entry.get("network", "")).strip().lower() != st.network:
                continue
            if str(entry.get("basin_tag", "")).strip().upper() != st.basin.upper():
                continue
            if str(entry.get("expected_unit", "")).strip().lower() != vm.unit.lower():
                continue
            cat_lon, cat_lat = entry["coords_original_catalog"]
            if (
                abs(float(cat_lon) - st.lon_wgs84) <= coord_tol_deg
                and abs(float(cat_lat) - st.lat_wgs84) <= coord_tol_deg
                and abs(float(entry["elevation_m"]) - st.elevation_m) <= elev_tol_m
            ):
                matches.append(entry)

    if len(matches) == 0:
        raise Dext3rContractError(
            f"Rejected Dext3r CSV {parsed.source_name}: station={st.station_name!r}, "
            f"network={st.network!r}, basin={st.basin!r}, variable={vm.variable_name!r}, "
            f"unit={vm.unit!r}, coords=({st.lon_wgs84}, {st.lat_wgs84}), elev={st.elevation_m} "
            f"does NOT match any entry in the official AdBPo Secchia target catalog."
        )
    if len(matches) > 1:
        raise Dext3rContractError(
            f"Ambiguous Secchia catalog reconciliation in {parsed.source_name}: "
            f"matched {len(matches)} entries ({[m['station_id'] for m in matches]})."
        )
    return matches[0]


def _expected_days_in_year_within_window(year: int, window_start: date, window_end: date) -> int:
    y_start = max(date(year, 1, 1), window_start)
    y_end = min(date(year, 12, 31), window_end)
    return (y_end - y_start).days + 1 if y_end >= y_start else 0


def validate_and_audit_dext3r_multiblock_csv(
    parsed: ParsedDext3rMultiBlockCsv,
    *,
    catalog_path: Path | None = None,
    window_start: date = DEXT3R_WINDOW_START,
    window_end: date = DEXT3R_WINDOW_END,
    allow_water_level_reference_only: bool = False,
    is_controlled_test_fixture: bool = False,
    provenance_evidence: VerifiedDext3rProvenance | None = None,
) -> Dext3rMultiBlockAudit:
    """Layer 2 semantic validation, catalog reconciliation, controlled normalization, and audit.

    Duplicate-date rejection and chronological ordering are mandatory and cannot be disabled.
    `provenance_evidence` must be either `None` or a `VerifiedDext3rProvenance` minted exclusively
    by `verify_csv_against_manifest()`; raw dicts or forged objects are rejected fail-closed.
    """
    if window_start > window_end:
        raise Dext3rMalformedFileError(
            f"Invalid analytical window in {parsed.source_name}: "
            f"window_start ({window_start.isoformat()}) > window_end ({window_end.isoformat()})."
        )

    if provenance_evidence is not None and (
        not isinstance(provenance_evidence, VerifiedDext3rProvenance)
        or provenance_evidence._token is not _PROVENANCE_VERIFICATION_TOKEN
    ):
        raise Dext3rContractError(
            "Invalid provenance_evidence: must be a VerifiedDext3rProvenance produced by "
            "verify_csv_against_manifest() (arbitrary dicts or forged objects are forbidden)."
        )

    st = parsed.station_metadata
    vm = parsed.variable_metadata

    # 1. Variable classification & strict unit parity
    var_kind = classify_dext3r_variable(vm.variable_name)
    if var_kind == Dext3rVariableKind.UNCLASSIFIED:
        raise Dext3rContractError(
            f"Unclassified Dext3r variable {vm.variable_name!r} in {parsed.source_name}."
        )
    if var_kind == Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE and not allow_water_level_reference_only:
        assert_not_water_level_as_discharge(var_kind, station_label=f"{st.station_name} ({st.network})")

    allowed_units = EXPECTED_UNITS_BY_KIND[var_kind]
    if vm.unit.lower() not in allowed_units:
        raise Dext3rContractError(
            f"Unit mismatch in {parsed.source_name}: variable {vm.variable_name!r} "
            f"({var_kind.value}) expects unit in {sorted(allowed_units)}, got {vm.unit!r}."
        )

    # 2. Network isolation & unique Secchia catalog reconciliation
    assert_simnpr_and_idrost_not_merged({st.network})
    catalog_raw = _load_secchia_catalog_raw(catalog_path)
    cat_entry = _reconcile_multiblock_with_catalog(parsed, var_kind, catalog_raw=catalog_raw)

    # 3. Mandatory duplicate-date & chronological ordering checks (never disabled, never sorted silently)
    all_date_counts: Counter[date] = Counter(r.obs_date for r in parsed.records)
    duplicate_dates = sorted(d for d, cnt in all_date_counts.items() if cnt > 1)
    if duplicate_dates:
        raise Dext3rMalformedFileError(
            f"Duplicate observation date(s) detected in {parsed.source_name}: "
            f"{[d.isoformat() for d in duplicate_dates[:10]]} (total={len(duplicate_dates)})."
        )

    prev_date: date | None = None
    for rec in parsed.records:
        if prev_date is not None and rec.obs_date < prev_date:
            raise Dext3rMalformedFileError(
                f"Out-of-order observation date in {parsed.source_name}: "
                f"{rec.obs_date.isoformat()} appears after {prev_date.isoformat()}."
            )
        prev_date = rec.obs_date

    # 4. Controlled window normalization (zero interpolation; out-of-window rows excluded from metrics)
    out_of_window_dates: list[str] = []
    in_window_records: list[Dext3rRawRecord] = []
    for rec in parsed.records:
        if window_start <= rec.obs_date <= window_end:
            in_window_records.append(rec)
        else:
            out_of_window_dates.append(rec.obs_date.isoformat())

    in_window_date_counts: Counter[date] = Counter(r.obs_date for r in in_window_records)
    duplicate_dates_in_window = sum(1 for c in in_window_date_counts.values() if c > 1)

    expected_days = (window_end - window_start).days + 1
    present_dates_set = {r.obs_date for r in in_window_records}
    omitted_calendar_days = expected_days - len(present_dates_set)

    normalized_obs: list[DailyObservation] = []
    valid_dates: set[date] = set()
    valid_values: list[float] = []
    explicit_empty_days = 0
    numeric_zero_days = 0

    for rec in in_window_records:
        # Dext3r exports no quality-flag column: raw_flag stays "" (never promoted to 'V')
        normalized_obs.append(
            DailyObservation(
                obs_date=rec.obs_date,
                value=rec.value,
                raw_flag="",
                unit=vm.unit,
            )
        )
        if rec.value is None:
            explicit_empty_days += 1
        elif rec.obs_date not in valid_dates:
            valid_dates.add(rec.obs_date)
            valid_values.append(rec.value)
            if rec.value == 0.0:
                numeric_zero_days += 1

    # 5. Quantitative gap, distribution, extreme, annual completeness, and Pettitt screening
    gap_metrics = compute_daily_gap_metrics(
        valid_dates, window_start=window_start, window_end=window_end
    )
    high_thr = 200.0 if var_kind == Dext3rVariableKind.PRECIPITATION_DAILY else 2000.0
    screening = screen_extreme_daily_values(
        normalized_obs,
        high_threshold=high_thr,
        allow_negative=(var_kind == Dext3rVariableKind.WATER_LEVEL_NOT_DISCHARGE),
    )

    if valid_values:
        summary_stats: dict[str, float | None] = {
            "min": round(min(valid_values), 4),
            "median": round(statistics.median(valid_values), 4),
            "mean": round(statistics.mean(valid_values), 4),
            "max": round(max(valid_values), 4),
        }
    else:
        summary_stats = {"min": None, "median": None, "mean": None, "max": None}

    by_year: dict[int, list[float]] = defaultdict(list)
    for obs in normalized_obs:
        if obs.value is not None:
            by_year[obs.obs_date.year].append(obs.value)

    annual_completeness: dict[int, dict[str, Any]] = {}
    eligible_years: list[int] = []
    excluded_incomplete_years: dict[int, dict[str, Any]] = {}
    for y in range(window_start.year, window_end.year + 1):
        exp_y = _expected_days_in_year_within_window(y, window_start, window_end)
        val_y = len(by_year.get(y, ()))
        comp_pct = round(100.0 * val_y / exp_y, 3) if exp_y > 0 else 0.0
        is_complete = comp_pct >= PETTITT_MIN_YEAR_COMPLETENESS_PCT
        annual_completeness[y] = {
            "valid_days": val_y,
            "expected_days": exp_y,
            "completeness_pct": comp_pct,
            "complete_year_ge_95pct": is_complete,
        }
        if is_complete and val_y > 0:
            eligible_years.append(y)
        else:
            excluded_incomplete_years[y] = {
                "valid_days": val_y,
                "expected_days": exp_y,
                "completeness_pct": comp_pct,
                "reason": "COMPLETENESS_BELOW_95PCT",
            }

    if var_kind == Dext3rVariableKind.PRECIPITATION_DAILY:
        annual_agg = [sum(by_year[y]) for y in eligible_years]
        agg_kind = "annual_sum"
    else:
        annual_agg = [statistics.mean(by_year[y]) for y in eligible_years]
        agg_kind = "annual_mean"
    pettitt = pettitt_change_point_screening(annual_agg, eligible_years)
    pettitt["annual_aggregation_kind"] = agg_kind
    pettitt["completeness_threshold_pct"] = PETTITT_MIN_YEAR_COMPLETENESS_PCT
    pettitt["eligible_years_used"] = eligible_years
    pettitt["excluded_incomplete_years"] = excluded_incomplete_years
    pettitt["complete_years_ge_95pct_count"] = len(eligible_years)
    pettitt["excluded_years_count"] = len(excluded_incomplete_years)

    # 6. Three strictly separated statuses: temporal coverage, anomaly screening, metrological validation
    max_miss = 10.0 if var_kind == Dext3rVariableKind.PRECIPITATION_DAILY else 15.0
    max_gap = 90 if var_kind == Dext3rVariableKind.PRECIPITATION_DAILY else 120
    coverage_insufficient = (
        gap_metrics["missing_pct"] > max_miss or gap_metrics["max_gap_days"] > max_gap
    )
    if coverage_insufficient:
        temporal_coverage_status = Dext3rCoverageVerdict.INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW
    elif duplicate_dates_in_window > 0 or screening["negatives_count"] > 0:
        temporal_coverage_status = Dext3rCoverageVerdict.QUANTITATIVE_COVERAGE_WITH_RESERVATIONS
    else:
        temporal_coverage_status = Dext3rCoverageVerdict.QUANTITATIVE_COVERAGE_ADMISSIBLE

    has_observed_anomaly = (
        screening["negatives_count"] > 0
        or screening["extremes_count"] > 0
        or (var_kind == Dext3rVariableKind.DISCHARGE_DAILY and numeric_zero_days > 0)
    )
    anomaly_screening_status = (
        Dext3rAnomalyScreeningStatus.REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES
        if has_observed_anomaly
        else Dext3rAnomalyScreeningStatus.NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED_QUALITY_FLAGS_ABSENT
    )
    metrological_validation_status = (
        Dext3rMetrologicalValidationStatus.PENDING_STATION_HISTORY_AND_METROLOGICAL_AUDIT
    )

    if provenance_evidence is not None:
        sha_info = provenance_evidence.to_dict()
        sha_verified = provenance_evidence.csv_verified_against_manifest
    else:
        sha_info = {
            "csv_verified_against_manifest": False,
            "computed_csv_sha256": None,
            "manifest_csv_sha256": None,
            "actual_csv_size_bytes": None,
            "csv_manifest_path": None,
            "parent_zip_verified_against_manifest": None,
            "parent_archive_sha256_link_verified": None,
            "computed_parent_zip_sha256": None,
            "parent_zip_manifest_path": None,
        }
        sha_verified = False

    if is_controlled_test_fixture:
        lifecycle = build_controlled_test_lifecycle(
            subject_id=parsed.source_name,
            rationale="Linea B2 controlled 4-block Dext3r test fixture (strictly non-empirical).",
        )
    else:
        acq = (
            DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED
            if sha_verified
            else DataAcquisitionStatus.PARTIALLY_ACQUIRED
        )
        qual_clean = (
            temporal_coverage_status == Dext3rCoverageVerdict.QUANTITATIVE_COVERAGE_ADMISSIBLE
            and anomaly_screening_status
            == Dext3rAnomalyScreeningStatus.NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED_QUALITY_FLAGS_ABSENT
        )
        qual = (
            DataQualityStatus.QUANTITATIVELY_AUDITED_ADMISSIBLE
            if qual_clean
            else DataQualityStatus.QUANTITATIVELY_AUDITED_WITH_RESERVATIONS
        )
        lifecycle = DatasetLifecycleStatus(
            subject_id=parsed.source_name,
            data_acquisition_status=acq,
            data_quality_status=qual,
            scientific_use_status=ScientificUseStatus.DIAGNOSTIC_AND_INVENTORY_ONLY,
            model_approval_status=ModelApprovalStatus.EMPIRICAL_DIAGNOSTIC_UNAPPROVED,
            scientific_data_or_model_approved_global=False,
            governance_rationale=(
                "ARPAE Dext3r 4-block structural parse, Secchia catalog reconciliation, and "
                "quantitative screening only (no quality flag column exported by Dext3r). "
                "Temporal coverage, anomaly screening, and metrological validation remain strictly "
                "separated; explicit scientific authorization remains required."
            ),
        )

    return Dext3rMultiBlockAudit(
        file_name=parsed.source_name,
        provider=parsed.provider,
        matched_catalog_station_id=str(cat_entry["station_id"]),
        matched_catalog_variable_id=str(cat_entry["variable_id"]),
        station_name=st.station_name,
        network=st.network,
        basin=st.basin,
        elevation_m=st.elevation_m,
        coords_wgs84=(st.lon_wgs84, st.lat_wgs84),
        variable_name=vm.variable_name,
        variable_kind=var_kind,
        unit=vm.unit,
        quality_flag_column_present=False,
        window_start=window_start,
        window_end=window_end,
        total_rows_parsed=len(parsed.records),
        out_of_window_rows_count=len(out_of_window_dates),
        out_of_window_dates=tuple(out_of_window_dates),
        in_window_rows_count=len(in_window_records),
        valid_numeric_days_in_window=len(valid_dates),
        explicit_empty_days_in_window=explicit_empty_days,
        omitted_calendar_days_in_window=omitted_calendar_days,
        numeric_zero_days_in_window=numeric_zero_days,
        duplicate_dates_count=duplicate_dates_in_window,
        validated_flag_days_in_window=0,
        days_without_quality_flag_in_window=len(valid_dates),
        gap_metrics=gap_metrics,
        summary_stats=summary_stats,
        extreme_and_negative_screening=screening,
        annual_completeness=annual_completeness,
        pettitt_screening=pettitt,
        temporal_coverage_status=temporal_coverage_status,
        anomaly_screening_status=anomaly_screening_status,
        metrological_validation_status=metrological_validation_status,
        sha256_verification=sha_info,
        normalized_window_observations=tuple(normalized_obs),
        lifecycle_status=lifecycle,
    )


def audit_dext3r_multiblock_csv_file(
    csv_path: Path,
    *,
    manifest_path: Path | None = None,
    parent_zip_path: Path | None = None,
    parent_zip_manifest_path: Path | None = None,
    catalog_path: Path | None = None,
    window_start: date = DEXT3R_WINDOW_START,
    window_end: date = DEXT3R_WINDOW_END,
    allow_water_level_reference_only: bool = False,
    is_controlled_test_fixture: bool = False,
) -> Dext3rMultiBlockAudit:
    """Verify CSV SHA-256 against `manifest_path` (and optional parent ZIP), parse 4-block CSV, and audit."""
    provenance: VerifiedDext3rProvenance | None = None
    if manifest_path is not None:
        provenance = verify_csv_against_manifest(
            csv_path,
            manifest_path,
            parent_zip_path=parent_zip_path,
            parent_zip_manifest_path=parent_zip_manifest_path,
        )
    elif parent_zip_path is not None or parent_zip_manifest_path is not None:
        raise Dext3rContractError(
            "parent_zip_path/parent_zip_manifest_path require manifest_path to verify the CSV first."
        )
    parsed = parse_dext3r_multiblock_csv(csv_path)
    return validate_and_audit_dext3r_multiblock_csv(
        parsed,
        catalog_path=catalog_path,
        window_start=window_start,
        window_end=window_end,
        allow_water_level_reference_only=allow_water_level_reference_only,
        is_controlled_test_fixture=is_controlled_test_fixture,
        provenance_evidence=provenance,
    )


# ---------------------------------------------------------------------------
# Legacy flat-table adapter (retained for controlled flat-table contract tests)
# ---------------------------------------------------------------------------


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
    raise Dext3rMalformedFileError(f"Unrecognized CSV delimiter in header: {header_line!r}")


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
    manifest_path: Path | None = None,
) -> Dext3rSeriesAudit:
    """Parse, validate schema/identity/units against catalog, and audit one flat-table Dext3r CSV.

    For real 4-block ARPAE-SIMC Dext3r exports, call `audit_dext3r_multiblock_csv_file()`.
    """
    if window_start > window_end:
        raise Dext3rMalformedFileError(
            f"Invalid analytical window in {csv_path.name}: {window_start} > {window_end}."
        )
    sha_verified = False
    if manifest_path is not None:
        sha_verified = verify_csv_against_manifest(csv_path, manifest_path).csv_verified_against_manifest

    raw_text = csv_path.read_text(encoding="utf-8-sig", errors="replace")
    lines = [ln for ln in raw_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if len(lines) < 2:
        raise Dext3rMalformedFileError(f"Dext3r CSV has no data rows: {csv_path.name}")
    if lines[0].strip() == EXPECTED_DEXT3R_PROVIDER:
        raise Dext3rUnsupportedFormatError(
            f"{csv_path.name} uses the real 4-block ARPAE-SIMC Dext3r format; "
            f"use audit_dext3r_multiblock_csv_file() (no implicit flat-table fallback)."
        )

    delim = _detect_delimiter(lines[0])
    reader = csv.DictReader(lines, delimiter=delim)
    fieldnames = list(reader.fieldnames or [])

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
        raise Dext3rMalformedFileError(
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
            raise Dext3rMalformedFileError(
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
            raise Dext3rMalformedFileError(
                f"Non-numeric non-sentinel value {raw_val!r} at date {d.isoformat()} in {csv_path.name}"
            ) from err
        if not math.isfinite(num_val):
            raise Dext3rMalformedFileError(
                f"Non-finite numeric value {raw_val!r} at date {d.isoformat()} in {csv_path.name}"
            )

        observations.append(DailyObservation(obs_date=d, value=num_val, raw_flag=flag_val, unit=unit_val))
        if d not in valid_dates:
            valid_dates.add(d)
            if num_val == 0.0:
                numeric_zero_days += 1
            if flag_val.upper() in VALIDATED_FLAGS:
                validated_flag_days += 1
            else:
                unvalidated_flag_days += 1

    assert_simnpr_and_idrost_not_merged(networks)
    if not station_ids or not raw_var_ids or not units:
        raise Dext3rMalformedFileError(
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

    allowed_units = EXPECTED_UNITS_BY_KIND[var_kind]
    norm_units = {u.lower() for u in units}
    if not norm_units.issubset(allowed_units):
        raise Dext3rContractError(
            f"Unit mismatch in {csv_path.name}: variable_kind={var_kind.value} expects units in "
            f"{sorted(allowed_units)}, got {sorted(units)}."
        )

    idx = catalog_index if catalog_index is not None else load_secchia_target_station_index()
    catalog_station_ids = {sid for (sid, _vid) in idx}
    matched: list[str] = []
    unmatched: list[str] = []

    for sid in sorted(station_ids):
        if sid not in catalog_station_ids:
            unmatched.append(sid)
            continue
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
            if sha_verified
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
