"""Contractual parser, provenance verifier, and quantitative auditor for SIR Toscana GeoJSON series (Linea B1).

Symmetric counterpart to arpae_dext3r_adapter.py (Linea B2), implementing two strict layers:
  - Layer 1 (parse_sir_toscana_json_text): validates the SIR Toscana GeoJSON Feature structure
    (type/geometry/properties/SerieDati), finite elevation & WGS84 bounds, verbatim raw_value_text,
    strict YYYY-MM-DD chronological parsing, and distinguishes SirToscanaUnsupportedFormatError
    from SirToscanaMalformedFileError.
  - Layer 2 (validate_and_audit_sir_toscana_series / audit_sir_toscana_json_file):
    - Reconciles station identity, unit, TipoDati, elevation, and basin membership against the
      reconciled Ombrone registry (config/gate12_ombrone_station_history_registry.yaml).
    - Enforces unforgeable SHA-256 verification via VerifiedSirToscanaProvenance minted exclusively
      by verify_sir_json_against_manifest().
    - Strictly preserves raw SIR quality flags (V, P, R, N, @, A, '') with ZERO automatic P->V
      promotion and ZERO reclassification of empty/unknown flags as valid.
    - Separates temporal coverage, anomaly screening, and metrological validation verdicts.
    - Runs Pettitt screening strictly on complete years (>= 95% valid days), explicitly recording
      excluded incomplete years.
    - Never promotes dataset_verified or scientific_data_or_model_approved_global.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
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
    compute_daily_gap_metrics,
    pettitt_change_point_screening,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OMBRONE_REGISTRY = REPO_ROOT / "config" / "gate12_ombrone_station_history_registry.yaml"

_PROVENANCE_TOKEN = object()

KNOWN_SIR_FLAGS = frozenset({"V", "P", "R", "N", "@"})
NUMERIC_USABLE_FLAGS = frozenset({"V", "P", "R", "N"})


class SirToscanaContractError(ValueError):
    """Base error raised when a SIR Toscana JSON violates structural, semantic, or provenance rules."""


class SirToscanaUnsupportedFormatError(SirToscanaContractError):
    """Raised when a JSON is structurally valid but outside the supported single-station daily SIR contract."""


class SirToscanaMalformedFileError(SirToscanaContractError):
    """Raised when a SIR Toscana JSON is malformed, truncated, non-finite, or chronologically broken."""


class SirVariableKind(str, Enum):
    PRECIPITATION_DAILY = "PRECIPITATION_DAILY"
    DISCHARGE_DAILY = "DISCHARGE_DAILY"


class SirCoverageVerdict(str, Enum):
    QUANTITATIVE_COVERAGE_ADMISSIBLE = "QUANTITATIVE_COVERAGE_ADMISSIBLE"
    INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW = "INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW"


class SirAnomalyScreeningVerdict(str, Enum):
    NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED = "NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED"
    REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES = "REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES"


class SirMetrologicalVerdict(str, Enum):
    PENDING_OFFICIAL_STATION_METADATA_AND_FLAG_AUDIT = "PENDING_OFFICIAL_STATION_METADATA_AND_FLAG_AUDIT"


@dataclass(frozen=True)
class VerifiedSirToscanaProvenance:
    """Unforgeable SHA-256 verification token minted exclusively by verify_sir_json_against_manifest()."""

    json_verified_against_manifest: bool
    computed_json_sha256: str
    manifest_path: str
    _token: object

    def __post_init__(self) -> None:
        if self._token is not _PROVENANCE_TOKEN:
            raise SirToscanaContractError(
                "VerifiedSirToscanaProvenance cannot be instantiated directly; "
                "use verify_sir_json_against_manifest()."
            )

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "json_verified_against_manifest": self.json_verified_against_manifest,
            "computed_json_sha256": self.computed_json_sha256,
            "manifest_path": self.manifest_path,
        }


@dataclass(frozen=True)
class SirDailyRecord:
    """Single parsed SIR Toscana daily record preserving verbatim raw text and raw quality flag."""

    obs_date: date
    raw_value_text: str | None
    raw_flag: str
    value: float | None  # None when flag=='@' or empty/unclassified or missing value


@dataclass(frozen=True)
class ParsedSirToscanaFeature:
    """Layer 1 output: structurally parsed SIR Toscana GeoJSON Feature."""

    station_code: str
    station_name: str
    comune: str
    provincia: str
    elevation_raw: str
    elevation_m: float
    coords_wgs84: tuple[float, float]
    unit: str
    tipo_dati: str
    variable_kind: SirVariableKind
    records: tuple[SirDailyRecord, ...]


@dataclass(frozen=True)
class SirToscanaSeriesAudit:
    """Layer 2 output: reconciled, audited SIR Toscana daily series with explicit governance separation."""

    file_name: str
    station_code: str
    station_name: str
    comune: str
    provincia: str
    elevation_m: float
    coords_wgs84: tuple[float, float]
    unit: str
    tipo_dati: str
    variable_kind: SirVariableKind
    epistemic_class: str
    basin_membership_class: str
    inside_official_watershed: bool
    window_start: date
    window_end: date
    total_rows_parsed: int
    in_window_rows_count: int
    out_of_window_rows_count: int
    valid_numeric_days_in_window: int
    validated_V_days_in_window: int
    prevalidated_P_days_in_window: int
    reconstructed_R_days_in_window: int
    non_validated_N_days_in_window: int
    explicit_missing_at_days_in_window: int
    unclassified_flag_days_in_window: int
    unclassified_flag_counts: dict[str, int]
    omitted_calendar_days_in_window: int
    numeric_zero_days_in_window: int
    flags_breakdown_in_window: dict[str, int]
    gap_metrics: dict[str, Any]
    summary_stats: dict[str, float | None]
    extreme_and_negative_screening: dict[str, Any]
    pettitt_screening: dict[str, Any]
    temporal_coverage_status: SirCoverageVerdict
    anomaly_screening_status: SirAnomalyScreeningVerdict
    metrological_validation_status: SirMetrologicalVerdict
    sha256_verification: dict[str, Any]
    lifecycle_status: DatasetLifecycleStatus
    normalized_window_observations: tuple[SirDailyRecord, ...]


def verify_sir_json_against_manifest(
    json_path: Path,
    manifest_path: Path,
) -> VerifiedSirToscanaProvenance:
    """Verify a SIR Toscana raw JSON file's size and SHA-256 against its frozen .manifest.json."""
    if not json_path.is_file():
        raise SirToscanaContractError(f"SIR JSON file not found: {json_path}")
    if not manifest_path.is_file():
        raise SirToscanaContractError(f"SIR manifest file not found: {manifest_path}")

    raw_bytes = json_path.read_bytes()
    computed_sha = hashlib.sha256(raw_bytes).hexdigest()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    expected_sha = manifest.get("sha256")
    expected_size = manifest.get("size_bytes")
    expected_name = manifest.get("original_filename")

    if expected_name and expected_name != json_path.name:
        raise SirToscanaContractError(
            f"Filename mismatch: manifest declares {expected_name!r}, got {json_path.name!r}"
        )
    if expected_size is not None and int(expected_size) != len(raw_bytes):
        raise SirToscanaContractError(
            f"Size mismatch for {json_path.name}: manifest={expected_size}, disk={len(raw_bytes)}"
        )
    if not expected_sha or str(expected_sha).lower() != computed_sha.lower():
        raise SirToscanaContractError(
            f"SHA-256 mismatch for {json_path.name}: manifest={expected_sha}, disk={computed_sha}"
        )

    return VerifiedSirToscanaProvenance(
        json_verified_against_manifest=True,
        computed_json_sha256=computed_sha,
        manifest_path=str(manifest_path),
        _token=_PROVENANCE_TOKEN,
    )


def _classify_sir_variable(tipo_dati: str, unit: str) -> SirVariableKind:
    td_up = tipo_dati.upper()
    unit_norm = unit.strip().lower()
    if "PLUVIOMETRIA" in td_up and "24 ORE" in td_up:
        if unit_norm != "mm":
            raise SirToscanaContractError(f"Unexpected precipitation unit for SIR Toscana: {unit!r}")
        return SirVariableKind.PRECIPITATION_DAILY
    if "IDROMETRIA" in td_up and "PORTATA GIORNALIERA" in td_up:
        if unit_norm not in ("mc/s", "m3/s", "m**3/s"):
            raise SirToscanaContractError(f"Unexpected discharge unit for SIR Toscana: {unit!r}")
        return SirVariableKind.DISCHARGE_DAILY
    if "IDROMETRIA" in td_up and ("LIVELLO" in td_up or unit_norm in ("m", "cm")):
        raise SirToscanaContractError(
            f"Water level series ({tipo_dati!r}, unit={unit!r}) cannot be ingested as discharge "
            "without a validated rating curve."
        )
    raise SirToscanaUnsupportedFormatError(
        f"Unsupported SIR Toscana TipoDati/unit combination: {tipo_dati!r} ({unit!r})"
    )


def parse_sir_toscana_json_text(raw_text: str) -> ParsedSirToscanaFeature:
    """Layer 1: parse a SIR Toscana single-station daily GeoJSON Feature fail-closed."""
    if not raw_text or not raw_text.strip():
        raise SirToscanaMalformedFileError("Empty SIR Toscana JSON input.")
    try:
        doc = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise SirToscanaMalformedFileError(f"Invalid JSON syntax: {exc}") from exc

    if not isinstance(doc, dict):
        raise SirToscanaMalformedFileError("Top-level SIR Toscana JSON must be an object.")
    doc_type = doc.get("type")
    if doc_type == "FeatureCollection":
        raise SirToscanaUnsupportedFormatError(
            "Multi-station FeatureCollection is outside the supported single-station SIR daily contract."
        )
    if doc_type != "Feature":
        raise SirToscanaMalformedFileError(f"Expected GeoJSON Feature, got type={doc_type!r}")

    geom = doc.get("geometry")
    props = doc.get("properties")
    if not isinstance(geom, dict) or not isinstance(props, dict):
        raise SirToscanaMalformedFileError("Missing or non-object geometry/properties in SIR Feature.")
    if geom.get("type") != "Point":
        raise SirToscanaUnsupportedFormatError(f"Expected Point geometry, got {geom.get('type')!r}")
    coords = geom.get("coordinates")
    if not isinstance(coords, list) or len(coords) < 2:
        raise SirToscanaMalformedFileError("Invalid Point coordinates in SIR Feature.")
    try:
        lon = float(coords[0])
        lat = float(coords[1])
    except (TypeError, ValueError) as exc:
        raise SirToscanaMalformedFileError(f"Non-numeric coordinates: {coords!r}") from exc
    if not (math.isfinite(lon) and -180.0 <= lon <= 180.0):
        raise SirToscanaMalformedFileError(f"Invalid/non-finite longitude: {lon!r}")
    if not (math.isfinite(lat) and -90.0 <= lat <= 90.0):
        raise SirToscanaMalformedFileError(f"Invalid/non-finite latitude: {lat!r}")

    for req_field in ("Codice", "Nome", "Comune", "Provincia", "Quota", "UnitaMisura", "TipoDati", "SerieDati"):
        if req_field not in props:
            raise SirToscanaMalformedFileError(f"Missing required property {req_field!r} in SIR Feature.")

    elevation_raw = str(props["Quota"])
    try:
        elevation_m = float(elevation_raw.strip().split()[0].replace(",", "."))
    except (IndexError, ValueError) as exc:
        raise SirToscanaMalformedFileError(f"Unparseable Quota {elevation_raw!r}") from exc
    if not math.isfinite(elevation_m):
        raise SirToscanaMalformedFileError(f"Non-finite Quota {elevation_raw!r}")

    tipo_dati = str(props["TipoDati"])
    unit = str(props["UnitaMisura"])
    var_kind = _classify_sir_variable(tipo_dati, unit)

    serie = props["SerieDati"]
    if not isinstance(serie, list) or not serie:
        raise SirToscanaMalformedFileError("SerieDati must be a non-empty list.")

    records: list[SirDailyRecord] = []
    seen_dates: set[date] = set()
    prev_date: date | None = None

    for idx, row in enumerate(serie):
        if not isinstance(row, dict) or "Data" not in row or "Valore" not in row or "TipoValore" not in row:
            raise SirToscanaMalformedFileError(f"Malformed SerieDati row at index {idx}: {row!r}")
        raw_date = str(row["Data"])
        if len(raw_date) < 10:
            raise SirToscanaMalformedFileError(f"Malformed Data field at index {idx}: {raw_date!r}")
        try:
            obs_date = date.fromisoformat(raw_date[:10])
        except ValueError as exc:
            raise SirToscanaMalformedFileError(f"Invalid date at index {idx}: {raw_date!r}") from exc

        if obs_date in seen_dates:
            raise SirToscanaMalformedFileError(f"Duplicate observation date {obs_date.isoformat()} at index {idx}")
        if prev_date is not None and obs_date < prev_date:
            raise SirToscanaMalformedFileError(
                f"Out-of-order observation date {obs_date.isoformat()} after {prev_date.isoformat()}"
            )
        seen_dates.add(obs_date)
        prev_date = obs_date

        raw_flag = "" if row["TipoValore"] is None else str(row["TipoValore"])
        raw_val_obj = row["Valore"]
        raw_val_text = None if raw_val_obj is None else str(raw_val_obj)

        # Missing flag '@' or unclassified/empty flag -> value stays None (never promoted to valid!)
        if raw_flag == "@" or raw_flag not in NUMERIC_USABLE_FLAGS:
            val: float | None = None
        else:
            if raw_val_text is None or raw_val_text.strip() == "":
                val = None
            else:
                try:
                    parsed_num = float(raw_val_text.strip().replace(",", "."))
                except ValueError as exc:
                    raise SirToscanaMalformedFileError(
                        f"Non-numeric Valore {raw_val_text!r} on {obs_date.isoformat()}"
                    ) from exc
                if not math.isfinite(parsed_num):
                    raise SirToscanaMalformedFileError(
                        f"Non-finite Valore {raw_val_text!r} on {obs_date.isoformat()}"
                    )
                val = parsed_num

        records.append(
            SirDailyRecord(
                obs_date=obs_date,
                raw_value_text=raw_val_text,
                raw_flag=raw_flag,
                value=val,
            )
        )

    return ParsedSirToscanaFeature(
        station_code=str(props["Codice"]),
        station_name=str(props["Nome"]),
        comune=str(props["Comune"]),
        provincia=str(props["Provincia"]),
        elevation_raw=elevation_raw,
        elevation_m=elevation_m,
        coords_wgs84=(lon, lat),
        unit=unit,
        tipo_dati=tipo_dati,
        variable_kind=var_kind,
        records=tuple(records),
    )


def _load_ombrone_registry(registry_path: Path) -> dict[str, Any]:
    if not registry_path.is_file():
        raise SirToscanaContractError(f"Ombrone station registry not found: {registry_path}")
    data = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("stations"), dict):
        raise SirToscanaContractError(f"Malformed Ombrone station registry: {registry_path}")
    return data


def validate_and_audit_sir_toscana_series(
    parsed: ParsedSirToscanaFeature,
    *,
    file_name: str = "<in-memory>",
    window_start: date = date(2004, 1, 1),
    window_end: date = date(2025, 12, 31),
    registry_path: Path = DEFAULT_OMBRONE_REGISTRY,
    verified_provenance: VerifiedSirToscanaProvenance | None = None,
    is_controlled_test_fixture: bool = False,
) -> SirToscanaSeriesAudit:
    """Layer 2: reconcile parsed SIR Toscana series against registry and run quantitative audit."""
    if window_end < window_start:
        raise SirToscanaMalformedFileError(f"Invalid analytical window: {window_start}..{window_end}")

    if verified_provenance is not None and not isinstance(verified_provenance, VerifiedSirToscanaProvenance):
        raise SirToscanaContractError(
            "verified_provenance must be a VerifiedSirToscanaProvenance minted by "
            "verify_sir_json_against_manifest(); arbitrary dicts/booleans are rejected."
        )

    registry = _load_ombrone_registry(registry_path)
    stations_reg: dict[str, Any] = registry["stations"]
    if parsed.station_code not in stations_reg:
        raise SirToscanaContractError(
            f"Station code {parsed.station_code!r} ({parsed.station_name!r}) does NOT match "
            "any entry in the reconciled Ombrone SIR registry."
        )
    reg_entry = stations_reg[parsed.station_code]
    if reg_entry["station_name"] != parsed.station_name:
        raise SirToscanaContractError(
            f"Station name mismatch for {parsed.station_code}: "
            f"registry={reg_entry['station_name']!r}, json={parsed.station_name!r}"
        )
    if reg_entry["unit"] != parsed.unit:
        raise SirToscanaContractError(
            f"Unit mismatch for {parsed.station_code}: registry={reg_entry['unit']!r}, json={parsed.unit!r}"
        )
    if reg_entry["sir_tipo_dati"] != parsed.tipo_dati:
        raise SirToscanaContractError(
            f"TipoDati mismatch for {parsed.station_code}: "
            f"registry={reg_entry['sir_tipo_dati']!r}, json={parsed.tipo_dati!r}"
        )

    basin_membership = str(reg_entry.get("basin_membership_class", "UNCLASSIFIED"))
    inside_watershed = bool(reg_entry.get("inside_official_watershed", False))

    in_window = [r for r in parsed.records if window_start <= r.obs_date <= window_end]
    out_of_window_count = len(parsed.records) - len(in_window)
    window_days = (window_end - window_start).days + 1
    omitted_days = window_days - len(in_window)

    flag_counts = Counter(r.raw_flag for r in in_window)
    unclassified_counts = {
        fl: cnt for fl, cnt in sorted(flag_counts.items()) if fl not in KNOWN_SIR_FLAGS
    }
    unclassified_total = sum(unclassified_counts.values())

    valid_obs = [r for r in in_window if r.value is not None]
    valid_dates = [r.obs_date for r in valid_obs]
    valid_values = [r.value for r in valid_obs if r.value is not None]

    gap_metrics = compute_daily_gap_metrics(
        valid_dates,
        window_start=window_start,
        window_end=window_end,
    )

    zero_days = sum(1 for v in valid_values if v == 0.0)
    negatives = [r for r in valid_obs if r.value is not None and r.value < 0.0]
    extreme_threshold = 200.0 if parsed.variable_kind == SirVariableKind.PRECIPITATION_DAILY else 2000.0
    extremes = [r for r in valid_obs if r.value is not None and r.value >= extreme_threshold]

    summary_stats: dict[str, float | None] = {
        "min": round(min(valid_values), 4) if valid_values else None,
        "median": round(statistics.median(valid_values), 4) if valid_values else None,
        "mean": round(statistics.mean(valid_values), 4) if valid_values else None,
        "max": round(max(valid_values), 4) if valid_values else None,
    }

    # Annual Pettitt screening strictly on complete years (>= 95% valid days)
    by_year: dict[int, list[float]] = defaultdict(list)
    for r in valid_obs:
        if r.value is not None:
            by_year[r.obs_date.year].append(r.value)

    all_window_years = list(range(window_start.year, window_end.year + 1))
    eligible_years: list[int] = []
    excluded_years: list[int] = []
    annual_series: list[float] = []
    for y in all_window_years:
        y_start = max(window_start, date(y, 1, 1))
        y_end = min(window_end, date(y, 12, 31))
        expected_y_days = (y_end - y_start).days + 1
        vals_y = by_year.get(y, [])
        if expected_y_days > 0 and (len(vals_y) / expected_y_days) >= 0.95:
            eligible_years.append(y)
            if parsed.variable_kind == SirVariableKind.PRECIPITATION_DAILY:
                annual_series.append(sum(vals_y))
            else:
                annual_series.append(statistics.mean(vals_y))
        else:
            excluded_years.append(y)

    if len(eligible_years) >= 10:
        pettitt = pettitt_change_point_screening(annual_series, eligible_years)
        pettitt["status"] = "COMPUTED"
    else:
        pettitt = {
            "status": "INSUFFICIENT_YEARS",
            "role": "screening_only",
            "p_approx": None,
            "significant_p_lt_0_05": None,
        }
    pettitt["eligible_years_used"] = eligible_years
    pettitt["complete_years_ge_95pct_count"] = len(eligible_years)
    pettitt["excluded_incomplete_years"] = excluded_years
    pettitt["excluded_years_count"] = len(excluded_years)

    # Coverage verdict (per model_config.yaml: <=10% rain / <=15% discharge; max_gap <=90d / <=120d)
    max_missing_pct = 10.0 if parsed.variable_kind == SirVariableKind.PRECIPITATION_DAILY else 15.0
    max_gap_limit = 90 if parsed.variable_kind == SirVariableKind.PRECIPITATION_DAILY else 120
    coverage_ok = (
        gap_metrics["missing_pct"] <= max_missing_pct
        and gap_metrics["max_gap_days"] <= max_gap_limit
        and len(valid_obs) > 0
    )
    cov_verdict = (
        SirCoverageVerdict.QUANTITATIVE_COVERAGE_ADMISSIBLE
        if coverage_ok
        else SirCoverageVerdict.INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW
    )

    has_anomalies = bool(negatives or extremes or unclassified_total > 0)
    anom_verdict = (
        SirAnomalyScreeningVerdict.REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES
        if has_anomalies
        else SirAnomalyScreeningVerdict.NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED
    )

    epistemic_class = (
        "DIRECT_OBSERVATION"
        if parsed.variable_kind == SirVariableKind.PRECIPITATION_DAILY
        else "OFFICIAL_DERIVED_PRODUCT"
    )

    if is_controlled_test_fixture:
        acq_status = DataAcquisitionStatus.SYNTHETIC_CONTROLLED_TEST_FIXTURE
        qual_status = DataQualityStatus.UNAUDITED
        use_status = ScientificUseStatus.CONTROLLED_SOFTWARE_TEST_ONLY
        model_status = ModelApprovalStatus.CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL
    else:
        acq_status = (
            DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED
            if (verified_provenance and verified_provenance.json_verified_against_manifest)
            else DataAcquisitionStatus.PARTIALLY_ACQUIRED
        )
        qual_status = (
            DataQualityStatus.QUANTITATIVELY_AUDITED_ADMISSIBLE
            if (coverage_ok and not has_anomalies and inside_watershed)
            else DataQualityStatus.QUANTITATIVELY_AUDITED_WITH_RESERVATIONS
        )
        use_status = ScientificUseStatus.DIAGNOSTIC_AND_INVENTORY_ONLY
        model_status = ModelApprovalStatus.EMPIRICAL_DIAGNOSTIC_UNAPPROVED

    lifecycle = DatasetLifecycleStatus(
        subject_id=f"sir_toscana:{parsed.station_code}:{parsed.variable_kind.value}",
        data_acquisition_status=acq_status,
        data_quality_status=qual_status,
        scientific_use_status=use_status,
        model_approval_status=model_status,
        scientific_data_or_model_approved_global=False,
        governance_rationale=(
            f"SIR Toscana B1 audit ({basin_membership}); P-flags never promoted to V; "
            "STATION_METADATA_VALIDATED=false."
        ),
    )

    sha_dict = (
        verified_provenance.to_public_dict()
        if verified_provenance is not None
        else {
            "json_verified_against_manifest": False,
            "computed_json_sha256": None,
            "manifest_path": None,
        }
    )

    return SirToscanaSeriesAudit(
        file_name=file_name,
        station_code=parsed.station_code,
        station_name=parsed.station_name,
        comune=parsed.comune,
        provincia=parsed.provincia,
        elevation_m=parsed.elevation_m,
        coords_wgs84=parsed.coords_wgs84,
        unit=parsed.unit,
        tipo_dati=parsed.tipo_dati,
        variable_kind=parsed.variable_kind,
        epistemic_class=epistemic_class,
        basin_membership_class=basin_membership,
        inside_official_watershed=inside_watershed,
        window_start=window_start,
        window_end=window_end,
        total_rows_parsed=len(parsed.records),
        in_window_rows_count=len(in_window),
        out_of_window_rows_count=out_of_window_count,
        valid_numeric_days_in_window=len(valid_obs),
        validated_V_days_in_window=flag_counts.get("V", 0),
        prevalidated_P_days_in_window=flag_counts.get("P", 0),
        reconstructed_R_days_in_window=flag_counts.get("R", 0),
        non_validated_N_days_in_window=flag_counts.get("N", 0),
        explicit_missing_at_days_in_window=flag_counts.get("@", 0),
        unclassified_flag_days_in_window=unclassified_total,
        unclassified_flag_counts=unclassified_counts,
        omitted_calendar_days_in_window=omitted_days,
        numeric_zero_days_in_window=zero_days,
        flags_breakdown_in_window=dict(sorted(flag_counts.items())),
        gap_metrics=gap_metrics,
        summary_stats=summary_stats,
        extreme_and_negative_screening={
            "negatives_count": len(negatives),
            "extremes_threshold": extreme_threshold,
            "extremes_count": len(extremes),
            "extremes_by_flag": dict(sorted(Counter(r.raw_flag for r in extremes).items())),
        },
        pettitt_screening=pettitt,
        temporal_coverage_status=cov_verdict,
        anomaly_screening_status=anom_verdict,
        metrological_validation_status=SirMetrologicalVerdict.PENDING_OFFICIAL_STATION_METADATA_AND_FLAG_AUDIT,
        sha256_verification=sha_dict,
        lifecycle_status=lifecycle,
        normalized_window_observations=tuple(in_window),
    )


def audit_sir_toscana_json_file(
    json_path: Path,
    *,
    manifest_path: Path | None = None,
    window_start: date = date(2004, 1, 1),
    window_end: date = date(2025, 12, 31),
    registry_path: Path = DEFAULT_OMBRONE_REGISTRY,
    is_controlled_test_fixture: bool = False,
) -> SirToscanaSeriesAudit:
    """High-level entry point: verify optional manifest SHA-256, parse JSON, and run Layer 2 audit."""
    verified_prov = (
        verify_sir_json_against_manifest(json_path, manifest_path)
        if manifest_path is not None
        else None
    )
    parsed = parse_sir_toscana_json_text(json_path.read_text(encoding="utf-8"))
    return validate_and_audit_sir_toscana_series(
        parsed,
        file_name=json_path.name,
        window_start=window_start,
        window_end=window_end,
        registry_path=registry_path,
        verified_provenance=verified_prov,
        is_controlled_test_fixture=is_controlled_test_fixture,
    )
