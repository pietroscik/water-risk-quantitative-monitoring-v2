"""Core governance contracts enforcing the architectural invariants of v2.0.

Scope (Phase 0): structural integrity, provenance manifests, synthetic-data isolation,
explicit missing-data handling, 5-level epistemic non-promotion, multi-variable
crosswalk conservation validation, and coverage gates. No statistical modeling,
simulation, or risk aggregation is implemented here.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

import yaml


class GovernanceViolationError(RuntimeError):
    """Raised when an architectural invariant is violated."""


class SyntheticDataInEmpiricalPipelineError(GovernanceViolationError):
    """Raised if synthetic test fixtures are passed to an empirical pipeline step."""


class MissingDataError(GovernanceViolationError):
    """Raised instead of applying a silent fallback when empirical data is absent."""


class InsufficientCoverageError(GovernanceViolationError):
    """Raised when publication is attempted without documented minimum coverage."""


class UnvalidatedDriverError(GovernanceViolationError):
    """Raised when aggregation is attempted before individual drivers are validated."""


class EpistemicPromotionError(GovernanceViolationError):
    """Raised when an output claims a stronger epistemic class than its weakest input."""


class CrosswalkConservationError(GovernanceViolationError):
    """Raised when a LAU x sub-basin crosswalk violates weight or conservation invariants."""


class DataOrigin(str, Enum):
    EMPIRICAL_OFFICIAL = "empirical_official"
    SYNTHETIC_TEST_FIXTURE = "synthetic_test_fixture"


class EpistemicClass(str, Enum):
    """Five-level epistemic taxonomy ordered from most observational (1) to most simulated (5)."""

    DIRECT_OBSERVATION = "DIRECT_OBSERVATION"
    OFFICIAL_DERIVED_PRODUCT = "OFFICIAL_DERIVED_PRODUCT"
    MODELLED_INDICATOR = "MODELLED_INDICATOR"
    STATISTICAL_ESTIMATE = "STATISTICAL_ESTIMATE"
    SIMULATION_OR_SCENARIO = "SIMULATION_OR_SCENARIO"


EPISTEMIC_RANK: dict[EpistemicClass, int] = {
    EpistemicClass.DIRECT_OBSERVATION: 1,
    EpistemicClass.OFFICIAL_DERIVED_PRODUCT: 2,
    EpistemicClass.MODELLED_INDICATOR: 3,
    EpistemicClass.STATISTICAL_ESTIMATE: 4,
    EpistemicClass.SIMULATION_OR_SCENARIO: 5,
}


class ValidationStatus(str, Enum):
    UNVALIDATED = "UNVALIDATED"
    PILOT_VALIDATED = "PILOT_VALIDATED"
    EMPIRICALLY_VALIDATED = "EMPIRICALLY_VALIDATED"


class MissingReasonCode(str, Enum):
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    SPATIAL_GAP = "SPATIAL_GAP"
    TEMPORAL_GAP = "TEMPORAL_GAP"
    LICENSE_RESTRICTED = "LICENSE_RESTRICTED"
    NOT_YET_ACQUIRED = "NOT_YET_ACQUIRED"
    SENTINEL_MISSING = "SENTINEL_MISSING"


class PublicationScope(str, Enum):
    PILOT = "pilot"
    REGIONAL = "regional"
    DISTRICT = "district"
    NATIONAL = "national"


class SourceVerificationStage(str, Enum):
    """Explicit progression separating portal probing, downloading, inspection, and verification."""

    CATALOGUED_ONLY = "catalogued_only"
    PORTAL_PROBED = "portal_probed"
    DOWNLOADED = "downloaded"
    INSPECTED = "inspected"
    VERIFIED = "verified"
    REJECTED_UNAVAILABLE = "rejected_unavailable"


class HazardClassificationStage(str, Enum):
    """Distinguishes raw overlapping/nested hazard geometries from mutually exclusive shares."""

    RAW_SOURCE_GEOMETRIES = "raw_source_geometries"
    MUTUALLY_EXCLUSIVE_CLASSIFIED = "mutually_exclusive_classified"


class MaupDimension(str, Enum):
    """Three distinct dimensions of MAUP sensitivity required by v2.0 methodology."""

    SCALE_EFFECT = "scale_effect"
    ZONING_EFFECT = "zoning_effect"
    WEIGHTING_VARIABLE_EFFECT = "weighting_variable_effect"


class HydrometeoVariableType(str, Enum):
    """Precipitation and river discharge require separate admissibility criteria."""

    PRECIPITATION = "precipitation"
    DISCHARGE = "discharge"


class VariableNature(str, Enum):
    EXTENSIVE = "extensive"
    INTENSIVE = "intensive"


class CrosswalkWeightBasis(str, Enum):
    AREA = "area"
    HYDROLOGICAL_CONTRIBUTING_AREA = "hydrological_contributing_area"
    FLOOD_HAZARD_POLYGON_AREA = "flood_hazard_polygon_area"
    POPULATION_CENSUS_CELLS = "population_census_cells"
    RESIDENTIAL_COMMERCIAL_BUILT_UP_AREA = "residential_commercial_built_up_area"
    INDUSTRIAL_COMMERCIAL_LAND_COVER = "industrial_commercial_land_cover"
    AGRICULTURAL_LAND_COVER_AREA = "agricultural_land_cover_area"


OFFICIAL_ITALIAN_DISTRICT_IDS: frozenset[str] = frozenset(
    {"ITA", "ITB", "ITC", "ITE", "ITF", "ITG", "ITH"}
)
HISTORICAL_DEPRECATED_DISTRICT_IDS: frozenset[str] = frozenset({"ITD"})
DEFAULT_MISSING_SENTINELS: frozenset[float] = frozenset({-1.0, -9999.0})


def compute_file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute a deterministic lowercase SHA-256 hex digest for a file."""
    if not path.is_file():
        raise MissingDataError(f"Required empirical file does not exist: {path}")
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_unchanged_during_execution(path: Path, sha256_before: str) -> None:
    """Ensure an empirical input dataset was not modified during pipeline execution."""
    sha256_after = compute_file_sha256(path)
    if sha256_after.lower() != sha256_before.lower():
        raise GovernanceViolationError(
            f"Empirical file mutated during execution: '{path}' "
            f"(before={sha256_before}, after={sha256_after})."
        )


def assert_empirical_path(path: Path) -> None:
    """Block any raw, relative, traversed, or symlinked path inside `synthetic`."""
    raw_parts = {part.lower() for part in path.parts}
    resolved_parts = {part.lower() for part in path.resolve().parts}
    if "synthetic" in raw_parts or "synthetic" in resolved_parts:
        raise SyntheticDataInEmpiricalPipelineError(
            f"Synthetic data path is forbidden in empirical pipeline: {path}"
        )


def assert_valid_utc_iso8601(timestamp: str) -> None:
    """Require an explicit ISO-8601 UTC timestamp (trailing 'Z' or '+00:00')."""
    if not timestamp or not timestamp.strip():
        raise GovernanceViolationError("Timestamp must be a non-empty ISO-8601 UTC string.")
    normalized = timestamp.strip()
    if not normalized.endswith(("Z", "+00:00")):
        raise GovernanceViolationError(
            f"Timestamp must explicitly specify UTC ('Z' or '+00:00'): {timestamp!r}"
        )
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as err:
        raise GovernanceViolationError(f"Invalid ISO-8601 timestamp: {timestamp!r}") from err
    if dt.utcoffset() is None or dt.utcoffset().total_seconds() != 0:
        raise GovernanceViolationError(f"Timestamp is not in UTC: {timestamp!r}")


def propagate_epistemic_class(
    input_classes: Iterable[EpistemicClass],
    claimed_output: EpistemicClass,
) -> EpistemicClass:
    """Enforce epistemic monotonicity: output cannot outrank its weakest input."""
    inputs = list(input_classes)
    if not inputs:
        raise GovernanceViolationError("At least one input epistemic class is required.")
    weakest_rank = max(EPISTEMIC_RANK[c] for c in inputs)
    if EPISTEMIC_RANK[claimed_output] < weakest_rank:
        weakest_class = max(inputs, key=lambda c: EPISTEMIC_RANK[c])
        raise EpistemicPromotionError(
            f"Illegal epistemic promotion: output claimed '{claimed_output.value}' "
            f"(rank {EPISTEMIC_RANK[claimed_output]}), but weakest input is "
            f"'{weakest_class.value}' (rank {weakest_rank})."
        )
    return claimed_output


@dataclass(frozen=True)
class ExplicitMissingState:
    """Structured record replacing any silent fallback when data is missing."""

    source_id: str
    reason_code: MissingReasonCode
    affected_units: tuple[str, ...]
    detail: str

    def __post_init__(self) -> None:
        if not self.source_id or not self.source_id.strip():
            raise GovernanceViolationError("ExplicitMissingState.source_id must be non-empty.")
        if not self.detail or not self.detail.strip():
            raise GovernanceViolationError("ExplicitMissingState.detail must be non-empty.")
        if not self.affected_units or any(not str(u).strip() for u in self.affected_units):
            raise GovernanceViolationError(
                "ExplicitMissingState.affected_units must contain at least one non-empty unit ID."
            )


def inspect_missing_values(
    values: Sequence[Any],
    unit_ids: Sequence[str],
    source_id: str,
    *,
    sentinels: Iterable[float] = DEFAULT_MISSING_SENTINELS,
    allow_explicit_state: bool = False,
) -> ExplicitMissingState | None:
    """Detect None, NaN, infinite values, and known missing sentinels (-1, -9999).

    Never coerces missing values to 0.0: either raises MissingDataError or returns
    an ExplicitMissingState listing every affected unit.
    """
    if len(values) != len(unit_ids):
        raise GovernanceViolationError("values and unit_ids must have equal length.")
    sentinel_set = {float(s) for s in sentinels}
    missing_units: list[str] = []
    for unit_id, val in zip(unit_ids, values):
        if val is None:
            missing_units.append(str(unit_id))
            continue
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            fval = float(val)
            if not math.isfinite(fval) or fval in sentinel_set:
                missing_units.append(str(unit_id))
        elif isinstance(val, str) and not val.strip():
            missing_units.append(str(unit_id))

    if not missing_units:
        return None

    state = ExplicitMissingState(
        source_id=source_id,
        reason_code=MissingReasonCode.SENTINEL_MISSING,
        affected_units=tuple(missing_units),
        detail=(
            f"Detected {len(missing_units)} missing/sentinel/non-finite entries in "
            f"source '{source_id}' (silent coercion to 0.0 is forbidden)."
        ),
    )
    if not allow_explicit_state:
        raise MissingDataError(state.detail + f" Affected units: {list(state.affected_units[:10])}")
    return state


@dataclass(frozen=True)
class DatasetProvenance:
    """Mandatory provenance manifest attached to every raw/intermediate/processed dataset."""

    dataset_id: str
    source_id: str
    data_origin: DataOrigin
    epistemic_class: EpistemicClass
    url: str
    acquired_at_utc: str
    reference_period: str
    license: str
    sha256: str
    version: str
    transformations: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        required_strings = {
            "dataset_id": self.dataset_id,
            "source_id": self.source_id,
            "url": self.url,
            "acquired_at_utc": self.acquired_at_utc,
            "reference_period": self.reference_period,
            "license": self.license,
            "version": self.version,
        }
        for name, value in required_strings.items():
            if not value or not value.strip():
                raise GovernanceViolationError(f"Provenance field '{name}' must be non-empty.")
        assert_valid_utc_iso8601(self.acquired_at_utc)
        if len(self.sha256) != 64 or any(c not in "0123456789abcdef" for c in self.sha256.lower()):
            raise GovernanceViolationError("Provenance field 'sha256' must be a 64-char hex digest.")
        if any(not t.strip() for t in self.transformations):
            raise GovernanceViolationError("Provenance transformations cannot contain empty strings.")

    def assert_empirical(self) -> None:
        if self.data_origin is not DataOrigin.EMPIRICAL_OFFICIAL:
            raise SyntheticDataInEmpiricalPipelineError(
                f"Dataset '{self.dataset_id}' has origin '{self.data_origin.value}', "
                "which is forbidden in empirical execution."
            )

    def verify_file(
        self,
        data_path: Path,
        *,
        allow_synthetic: bool = False,
        known_sources: Iterable[str] | None = None,
        stage: str | None = None,
    ) -> None:
        if not allow_synthetic:
            self.assert_empirical()
            assert_empirical_path(data_path)
            if known_sources is not None and self.source_id not in set(known_sources):
                raise GovernanceViolationError(
                    f"Unknown empirical source_id '{self.source_id}' not registered in config/sources.yaml."
                )
        resolved_parts = {p.lower() for p in data_path.resolve().parts}
        if (stage == "raw" or (stage is None and "raw" in resolved_parts)) and self.transformations:
            raise GovernanceViolationError(
                f"Raw dataset '{self.dataset_id}' must have empty transformations; "
                f"found {list(self.transformations)}."
            )
        actual_sha256 = compute_file_sha256(data_path)
        if actual_sha256.lower() != self.sha256.lower():
            raise GovernanceViolationError(
                f"SHA-256 mismatch for '{data_path}': expected {self.sha256}, got {actual_sha256}."
            )

    def to_json(self) -> str:
        payload = asdict(self)
        payload["data_origin"] = self.data_origin.value
        payload["epistemic_class"] = self.epistemic_class.value
        payload["transformations"] = list(self.transformations)
        return json.dumps(payload, indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, raw_json: str) -> DatasetProvenance:
        payload = json.loads(raw_json)
        return cls(
            dataset_id=payload["dataset_id"],
            source_id=payload["source_id"],
            data_origin=DataOrigin(payload["data_origin"]),
            epistemic_class=EpistemicClass(payload["epistemic_class"]),
            url=payload["url"],
            acquired_at_utc=payload["acquired_at_utc"],
            reference_period=payload["reference_period"],
            license=payload["license"],
            sha256=payload["sha256"],
            version=payload["version"],
            transformations=tuple(payload.get("transformations", ())),
        )


def verify_dataset_bundle(
    data_path: Path,
    manifest_path: Path | None = None,
    *,
    known_sources: Iterable[str] | None = None,
    stage: str | None = None,
) -> DatasetProvenance:
    """Verify an empirical dataset alongside its mandatory adjacent .manifest.json file."""
    assert_empirical_path(data_path)
    expected_manifest = manifest_path or Path(f"{data_path}.manifest.json")
    assert_empirical_path(expected_manifest)
    if not expected_manifest.is_file():
        raise MissingDataError(f"Missing mandatory provenance manifest: {expected_manifest}")
    provenance = DatasetProvenance.from_json(expected_manifest.read_text(encoding="utf-8"))
    provenance.verify_file(data_path, allow_synthetic=False, known_sources=known_sources, stage=stage)
    return provenance


class ManifestVerificationStatus(str, Enum):
    """Distinguishes full SHA-256 verification on disk from metadata-only manifest validation."""

    CONTENT_AND_SHA256_VERIFIED = "content_and_sha256_verified"
    METADATA_ONLY_RAW_ABSENT = "metadata_only_raw_absent"


@dataclass(frozen=True)
class ManifestAuditEntry:
    """Audit outcome for one empirical manifest (never conflates absent raw file with verified data)."""

    manifest_path: Path
    data_path: Path
    dataset_id: str
    source_id: str
    status: ManifestVerificationStatus


@dataclass(frozen=True)
class ManifestAuditSummary:
    """Aggregated result of auditing an empirical data stage (raw/intermediate/processed)."""

    stage: str
    entries: tuple[ManifestAuditEntry, ...]

    @property
    def content_verified_count(self) -> int:
        return sum(
            1
            for e in self.entries
            if e.status is ManifestVerificationStatus.CONTENT_AND_SHA256_VERIFIED
        )

    @property
    def metadata_only_raw_absent_count(self) -> int:
        return sum(
            1
            for e in self.entries
            if e.status is ManifestVerificationStatus.METADATA_ONLY_RAW_ABSENT
        )


def verify_manifest_metadata(
    manifest_path: Path,
    *,
    known_sources: Iterable[str] | None = None,
    stage: str | None = None,
) -> DatasetProvenance:
    """Validate manifest JSON syntax, empirical origin, UTC timestamp, SHA-256 format, and source_id.

    Does NOT verify the paired data file's bytes on disk (use `verify_dataset_bundle` for that).
    """
    assert_empirical_path(manifest_path)
    if not manifest_path.is_file():
        raise MissingDataError(f"Manifest file does not exist: {manifest_path}")
    provenance = DatasetProvenance.from_json(manifest_path.read_text(encoding="utf-8"))
    provenance.assert_empirical()
    if known_sources is not None and provenance.source_id not in set(known_sources):
        raise GovernanceViolationError(
            f"Unknown empirical source_id '{provenance.source_id}' not registered in config/sources.yaml."
        )
    resolved_parts = {p.lower() for p in manifest_path.resolve().parts}
    if (stage == "raw" or (stage is None and "raw" in resolved_parts)) and provenance.transformations:
        raise GovernanceViolationError(
            f"Raw manifest '{provenance.dataset_id}' must have empty transformations; "
            f"found {list(provenance.transformations)}."
        )
    return provenance


def audit_empirical_data_stage(
    stage_dir: Path,
    *,
    known_sources: Iterable[str],
    stage: str,
    require_raw_files: bool = False,
) -> ManifestAuditSummary:
    """Audit all empirical data files and manifests under a stage directory (`raw`/`intermediate`/`processed`).

    Rules:
    1. Every non-manifest data file present on disk MUST have an adjacent `.manifest.json` and pass
       full SHA-256 content verification (`CONTENT_AND_SHA256_VERIFIED`).
    2. Every `.manifest.json` whose paired data file is absent (e.g., in CI where raw binaries are
       gitignored) is validated structurally (`verify_manifest_metadata`) and explicitly recorded as
       `METADATA_ONLY_RAW_ABSENT` — NEVER counted as content-verified.
    3. If `require_raw_files=True`, any manifest with a missing paired data file raises `MissingDataError`.
    """
    if not stage_dir.is_dir():
        return ManifestAuditSummary(stage=stage, entries=())

    known_set = set(known_sources)
    entries: list[ManifestAuditEntry] = []
    verified_manifest_paths: set[Path] = set()

    # Pass 1: every present data file MUST pass full SHA-256 bundle verification.
    for item in sorted(stage_dir.rglob("*")):
        if item.is_dir() or item.name == ".gitkeep" or item.name.endswith(".manifest.json"):
            continue
        manifest_path = Path(f"{item}.manifest.json")
        prov = verify_dataset_bundle(item, manifest_path, known_sources=known_set, stage=stage)
        verified_manifest_paths.add(manifest_path.resolve())
        entries.append(
            ManifestAuditEntry(
                manifest_path=manifest_path,
                data_path=item,
                dataset_id=prov.dataset_id,
                source_id=prov.source_id,
                status=ManifestVerificationStatus.CONTENT_AND_SHA256_VERIFIED,
            )
        )

    # Pass 2: every manifest whose paired data file is absent (e.g. CI) undergoes metadata-only validation.
    for manifest_path in sorted(stage_dir.rglob("*.manifest.json")):
        if manifest_path.resolve() in verified_manifest_paths:
            continue
        prov = verify_manifest_metadata(manifest_path, known_sources=known_set, stage=stage)
        data_path = Path(str(manifest_path).removesuffix(".manifest.json"))
        if require_raw_files:
            raise MissingDataError(
                f"Manifest '{manifest_path.name}' has no paired data file on disk at '{data_path}': "
                "manifest metadata alone does not constitute dataset content verification."
            )
        entries.append(
            ManifestAuditEntry(
                manifest_path=manifest_path,
                data_path=data_path,
                dataset_id=prov.dataset_id,
                source_id=prov.source_id,
                status=ManifestVerificationStatus.METADATA_ONLY_RAW_ABSENT,
            )
        )

    return ManifestAuditSummary(stage=stage, entries=tuple(entries))


@dataclass(frozen=True)
class CoverageThresholds:
    min_lau_covered_pct: float = 95.0
    min_population_covered_pct: float = 98.0
    min_districts_covered_count: int = 7
    min_climatological_years: int = 30

    @classmethod
    def from_yaml_config(
        cls,
        model_config_path: Path,
        section: str = "national_publication",
    ) -> CoverageThresholds:
        cfg = yaml.safe_load(model_config_path.read_text(encoding="utf-8"))
        sec = cfg["coverage_thresholds"][section]
        return cls(
            min_lau_covered_pct=float(sec["min_lau_covered_pct"]),
            min_population_covered_pct=float(sec["min_population_covered_pct"]),
            min_districts_covered_count=int(sec["min_districts_covered_count"]),
            min_climatological_years=int(sec["min_climatological_years"]),
        )


@dataclass(frozen=True)
class CoverageReport:
    """Explicit spatial and temporal coverage declaration required for every output."""

    scope: PublicationScope
    driver_id: str
    lau_covered_pct: float
    population_covered_pct: float
    districts_covered_count: int
    temporal_years_covered: int
    missing_states: tuple[ExplicitMissingState, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not self.driver_id or not self.driver_id.strip():
            raise GovernanceViolationError("CoverageReport.driver_id must be non-empty.")
        for field_name, pct in (
            ("lau_covered_pct", self.lau_covered_pct),
            ("population_covered_pct", self.population_covered_pct),
        ):
            if not math.isfinite(pct) or pct < 0.0 or pct > 100.0:
                raise GovernanceViolationError(
                    f"CoverageReport.{field_name} must be finite in [0, 100], got {pct}."
                )
        if not (0 <= self.districts_covered_count <= len(OFFICIAL_ITALIAN_DISTRICT_IDS)):
            raise GovernanceViolationError(
                f"CoverageReport.districts_covered_count must be in [0, 7], got {self.districts_covered_count}."
            )
        if self.temporal_years_covered < 0:
            raise GovernanceViolationError(
                f"CoverageReport.temporal_years_covered must be >= 0, got {self.temporal_years_covered}."
            )

    def _check_thresholds(self, limits: CoverageThresholds, label: str) -> None:
        failures: list[str] = []
        if self.lau_covered_pct < limits.min_lau_covered_pct:
            failures.append(
                f"LAU coverage {self.lau_covered_pct:.2f}% < {limits.min_lau_covered_pct:.2f}%"
            )
        if self.population_covered_pct < limits.min_population_covered_pct:
            failures.append(
                f"Population coverage {self.population_covered_pct:.2f}% < "
                f"{limits.min_population_covered_pct:.2f}%"
            )
        if self.districts_covered_count < limits.min_districts_covered_count:
            failures.append(
                f"Districts covered {self.districts_covered_count} < "
                f"{limits.min_districts_covered_count}"
            )
        if self.temporal_years_covered < limits.min_climatological_years:
            failures.append(
                f"Temporal coverage {self.temporal_years_covered}y < "
                f"{limits.min_climatological_years}y"
            )
        if failures:
            raise InsufficientCoverageError(
                f"{label} blocked for driver '{self.driver_id}': " + "; ".join(failures)
            )

    def assert_national_publishable(self, thresholds: CoverageThresholds | None = None) -> None:
        if self.scope is not PublicationScope.NATIONAL:
            raise InsufficientCoverageError(
                f"Coverage scope is '{self.scope.value}', not 'national'."
            )
        self._check_thresholds(thresholds or CoverageThresholds(), "National publication")

    def assert_pilot_validatable(self, thresholds: CoverageThresholds | None = None) -> None:
        if self.scope is not PublicationScope.PILOT:
            raise InsufficientCoverageError(
                f"Coverage scope is '{self.scope.value}', not 'pilot'."
            )
        pilot_defaults = CoverageThresholds(
            min_lau_covered_pct=98.0,
            min_population_covered_pct=99.0,
            min_districts_covered_count=2,
            min_climatological_years=20,
        )
        self._check_thresholds(thresholds or pilot_defaults, "Pilot validation")


@dataclass(frozen=True)
class CrosswalkWeightRow:
    """Single row of a variable-specific LAU x sub-basin spatial crosswalk."""

    source_unit_id: str
    target_unit_id: str
    weight: float
    variable_profile: str
    weight_basis: CrosswalkWeightBasis
    support_value: float | None = None


def validate_crosswalk_weights(
    rows: Sequence[CrosswalkWeightRow],
    *,
    variable_nature: VariableNature,
    expected_profile: str,
    expected_basis: CrosswalkWeightBasis,
    tolerance: float = 1e-6,
) -> None:
    """Validate weight non-negativity, profile/basis homogeneity, and normalization."""
    if not rows:
        raise CrosswalkConservationError("Crosswalk table cannot be empty.")

    grouped_sums: dict[str, float] = defaultdict(float)
    seen_pairs: set[tuple[str, str]] = set()
    for row in rows:
        if row.variable_profile != expected_profile:
            raise CrosswalkConservationError(
                f"Crosswalk profile mismatch: expected '{expected_profile}', got '{row.variable_profile}'."
            )
        if row.weight_basis is not expected_basis:
            raise CrosswalkConservationError(
                f"Crosswalk weight basis mismatch: expected '{expected_basis.value}', got '{row.weight_basis.value}'."
            )
        if not math.isfinite(row.weight) or row.weight < 0.0 or row.weight > 1.0 + tolerance:
            raise CrosswalkConservationError(
                f"Invalid crosswalk weight {row.weight} for ({row.source_unit_id} -> {row.target_unit_id})."
            )
        pair = (row.source_unit_id, row.target_unit_id)
        if pair in seen_pairs:
            raise CrosswalkConservationError(f"Duplicate crosswalk pair detected: {pair}.")
        seen_pairs.add(pair)

        group_key = (
            row.source_unit_id if variable_nature is VariableNature.EXTENSIVE else row.target_unit_id
        )
        grouped_sums[group_key] += row.weight

    for unit_id, total_w in grouped_sums.items():
        if abs(total_w - 1.0) > tolerance:
            raise CrosswalkConservationError(
                f"Crosswalk weight sum violation for {variable_nature.value} unit '{unit_id}': "
                f"sum={total_w:.9f}, expected 1.0 +/- {tolerance}."
            )


def validate_crosswalk_physical_support(
    rows: Sequence[CrosswalkWeightRow],
    *,
    variable_nature: VariableNature,
    expected_profile: str,
    expected_basis: CrosswalkWeightBasis,
    tolerance: float = 1e-6,
) -> None:
    """Verify physical/statistical adequacy of crosswalk weights beyond mass conservation.

    Enforces:
    1. All structural weight invariants (non-negativity, profile/basis match, sum == 1).
    2. Explicit finite non-negative support_value on every row.
    3. Zero-support rule: weight MUST be 0.0 wherever physical/economic support is 0.0.
    4. Exact proportionality: weight == support_value / group_support_total within tolerance.
    """
    validate_crosswalk_weights(
        rows,
        variable_nature=variable_nature,
        expected_profile=expected_profile,
        expected_basis=expected_basis,
        tolerance=tolerance,
    )

    group_rows: dict[str, list[CrosswalkWeightRow]] = defaultdict(list)
    for row in rows:
        if row.support_value is None or not math.isfinite(row.support_value) or row.support_value < 0.0:
            raise CrosswalkConservationError(
                f"Missing or invalid physical support_value {row.support_value} "
                f"for ({row.source_unit_id} -> {row.target_unit_id})."
            )
        if row.support_value == 0.0 and row.weight > 0.0:
            raise CrosswalkConservationError(
                f"Zero-support rule violated for ({row.source_unit_id} -> {row.target_unit_id}): "
                f"assigned weight={row.weight} where physical support is 0.0."
            )
        group_key = (
            row.source_unit_id if variable_nature is VariableNature.EXTENSIVE else row.target_unit_id
        )
        group_rows[group_key].append(row)

    for unit_id, members in group_rows.items():
        total_support = sum(float(r.support_value or 0.0) for r in members)
        if total_support <= 0.0:
            raise CrosswalkConservationError(
                f"Total physical support is zero for {variable_nature.value} unit '{unit_id}': "
                "cannot construct physically valid weights without explicit MissingDataError."
            )
        for row in members:
            expected_w = float(row.support_value or 0.0) / total_support
            if abs(row.weight - expected_w) > tolerance:
                raise CrosswalkConservationError(
                    f"Physical proportionality violated for ({row.source_unit_id} -> {row.target_unit_id}): "
                    f"weight={row.weight:.9f} != support_share={expected_w:.9f} (tol={tolerance})."
                )


def assert_extensive_conservation(
    source_values: Mapping[str, float],
    target_values: Mapping[str, float],
    *,
    rtol: float = 1e-6,
    atol: float = 1e-9,
) -> None:
    """Ensure total mass/count/value is conserved across an extensive crosswalk."""
    if not source_values or not target_values:
        raise CrosswalkConservationError("Source and target value mappings must be non-empty.")
    for label, mapping in (("source", source_values), ("target", target_values)):
        for unit, val in mapping.items():
            if not math.isfinite(val):
                raise CrosswalkConservationError(f"Non-finite {label} value for unit '{unit}': {val}")
    src_total = sum(source_values.values())
    tgt_total = sum(target_values.values())
    if not math.isclose(src_total, tgt_total, rel_tol=rtol, abs_tol=atol):
        raise CrosswalkConservationError(
            f"Extensive mass conservation failed: source_total={src_total}, target_total={tgt_total}."
        )


def assert_intensive_bounds_preserved(
    source_values: Mapping[str, float],
    target_values: Mapping[str, float],
    *,
    atol: float = 1e-9,
) -> None:
    """Ensure convex-weighted intensive targets stay within [min(source), max(source)]."""
    if not source_values or not target_values:
        raise CrosswalkConservationError("Source and target value mappings must be non-empty.")
    src_vals = list(source_values.values())
    if any(not math.isfinite(v) for v in src_vals):
        raise CrosswalkConservationError("Non-finite value detected in intensive source mapping.")
    lo, hi = min(src_vals), max(src_vals)
    for unit, val in target_values.items():
        if not math.isfinite(val) or val < lo - atol or val > hi + atol:
            raise CrosswalkConservationError(
                f"Intensive bounds violated for target unit '{unit}': "
                f"value={val} outside [{lo}, {hi}]."
            )


@dataclass(frozen=True)
class GeographicHierarchyRelation:
    """Explicit 4-level relational mapping (region, district, basin, subbasin)."""

    cod_reg: str
    district_id: str
    basin_id: str
    subbasin_id: str


def validate_geographic_hierarchy_relations(
    relations: Sequence[GeographicHierarchyRelation],
) -> None:
    """Validate 4-level relational consistency.

    Enforces:
    - Every district_id is one of the 7 current WISE/EEA Italian districts (rejects ITD/ITN).
    - Strict tree in hydrography: each subbasin_id belongs to exactly one basin_id,
      and each basin_id belongs to exactly one district_id.
    - Many-to-many allowed between administrative region (cod_reg) and district_id.
    """
    if not relations:
        raise GovernanceViolationError("Geographic hierarchy relations cannot be empty.")

    subbasin_to_basin: dict[str, str] = {}
    basin_to_district: dict[str, str] = {}
    for rel in relations:
        if not rel.cod_reg.strip() or not rel.basin_id.strip() or not rel.subbasin_id.strip():
            raise GovernanceViolationError(f"Empty geographic key in relation: {rel}")
        if rel.district_id in HISTORICAL_DEPRECATED_DISTRICT_IDS:
            raise GovernanceViolationError(
                f"Deprecated historical district_id '{rel.district_id}' cannot be used as active RBD."
            )
        if rel.district_id not in OFFICIAL_ITALIAN_DISTRICT_IDS:
            raise GovernanceViolationError(
                f"Invalid hydrographic district_id '{rel.district_id}' "
                f"(allowed: {sorted(OFFICIAL_ITALIAN_DISTRICT_IDS)})."
            )
        prev_basin = subbasin_to_basin.get(rel.subbasin_id)
        if prev_basin is not None and prev_basin != rel.basin_id:
            raise GovernanceViolationError(
                f"Inconsistent hierarchy: subbasin '{rel.subbasin_id}' mapped to multiple basins "
                f"('{prev_basin}' and '{rel.basin_id}')."
            )
        subbasin_to_basin[rel.subbasin_id] = rel.basin_id

        prev_dist = basin_to_district.get(rel.basin_id)
        if prev_dist is not None and prev_dist != rel.district_id:
            raise GovernanceViolationError(
                f"Inconsistent hierarchy: basin '{rel.basin_id}' mapped to multiple districts "
                f"('{prev_dist}' and '{rel.district_id}')."
            )
        basin_to_district[rel.basin_id] = rel.district_id


def validate_mutually_exclusive_hazard_shares(
    p3_share: float,
    p2_share: float,
    p1_share: float,
    *,
    stage: HazardClassificationStage = HazardClassificationStage.MUTUALLY_EXCLUSIVE_CLASSIFIED,
    priority_rule: str = "P3 > P2 > P1",
    tolerance: float = 1e-6,
) -> float:
    """Verify mutually exclusive P3/P2/P1 territorial shares and return unclassified share.

    Must NOT be applied blindly to raw source geometries (which may be nested or overlapping).
    Returns `unclassified_share = max(0.0, 1.0 - (p3 + p2 + p1))` after verifying non-overlap.
    """
    if stage is not HazardClassificationStage.MUTUALLY_EXCLUSIVE_CLASSIFIED:
        raise GovernanceViolationError(
            "Mutual-exclusivity check (P3 + P2 + P1 <= 1) cannot be applied directly to raw "
            "source geometries: verify source semantics and build mutually exclusive polygons first."
        )
    if not priority_rule.strip():
        raise GovernanceViolationError("An explicit classification priority_rule must be declared.")

    shares = {"P3": p3_share, "P2": p2_share, "P1": p1_share}
    for label, val in shares.items():
        if not math.isfinite(val) or val < 0.0 or val > 1.0 + tolerance:
            raise CrosswalkConservationError(
                f"Invalid hazard share for {label}: {val} (must be finite in [0, 1])."
            )
    total = p3_share + p2_share + p1_share
    if total > 1.0 + tolerance:
        raise CrosswalkConservationError(
            f"Overlapping hazard shares detected (P3+P2+P1 = {total:.6f} > 1.0) under rule "
            f"'{priority_rule}': polygons must be made mutually exclusive before computing shares."
        )
    return max(0.0, 1.0 - total)


@dataclass(frozen=True)
class CumulativeFloodHazardAreas:
    """Validated raw nested/cumulative flood hazard areas (P3 subset P2 subset P1)."""

    p3_area: float
    p2_area: float
    p1_area: float
    total_area: float
    boundary_vintage_excess: float


@dataclass(frozen=True)
class MutuallyExclusiveFloodShares:
    """Post-decomposition mutually exclusive flood shares derived from nested P3 <= P2 <= P1."""

    p3_share: float
    p2_only_share: float
    p1_only_share: float
    unclassified_share: float
    priority_rule: str
    normalization_area: float
    boundary_vintage_excess: float


def validate_cumulative_flood_hazard_hierarchy(
    p3_area: float,
    p2_area: float,
    p1_area: float,
    total_area: float,
    *,
    area_tolerance: float = 1e-3,
) -> CumulativeFloodHazardAreas:
    """Validate raw nested/cumulative hydraulic flood areas (P3 subset P2 subset P1).

    Does NOT impose mutual exclusivity on raw P3/P2/P1 areas (which are cumulative in ISPRA IdroGEO).
    Records any boundary-vintage excess `max(0, P1 - total_area)` explicitly instead of hiding it.
    """
    for label, val in (
        ("P3", p3_area),
        ("P2", p2_area),
        ("P1", p1_area),
        ("total_area", total_area),
    ):
        if not math.isfinite(val) or val < 0.0:
            raise CrosswalkConservationError(
                f"Invalid flood hazard area for {label}: {val} (must be finite and >= 0)."
            )
    if total_area <= 0.0:
        raise CrosswalkConservationError("total_area must be strictly positive.")
    if p3_area > p2_area + area_tolerance or p2_area > p1_area + area_tolerance:
        raise CrosswalkConservationError(
            f"Cumulative flood nesting violated (expected P3 <= P2 <= P1): "
            f"P3={p3_area}, P2={p2_area}, P1={p1_area}."
        )
    return CumulativeFloodHazardAreas(
        p3_area=p3_area,
        p2_area=p2_area,
        p1_area=p1_area,
        total_area=total_area,
        boundary_vintage_excess=max(0.0, p1_area - total_area),
    )


def decompose_cumulative_flood_to_mutually_exclusive_shares(
    p3_area: float,
    p2_area: float,
    p1_area: float,
    total_area: float,
    *,
    priority_rule: str = "P3 > P2 > P1",
    area_tolerance: float = 1e-3,
) -> MutuallyExclusiveFloodShares:
    """Transform validated cumulative flood areas (P3 <= P2 <= P1) into disjoint territorial shares.

    Step 1: validate raw cumulative nesting (`validate_cumulative_flood_hazard_hierarchy`).
    Step 2: decompose into disjoint increments (`P3`, `P2 - P3`, `P1 - P2`).
    Step 3: validate post-decomposition shares via `validate_mutually_exclusive_hazard_shares`.
    """
    cum = validate_cumulative_flood_hazard_hierarchy(
        p3_area, p2_area, p1_area, total_area, area_tolerance=area_tolerance
    )
    denom = max(cum.total_area, cum.p1_area)
    p3_only = min(cum.p3_area, denom)
    p2_only = max(0.0, min(cum.p2_area, denom) - p3_only)
    p1_only = max(0.0, min(cum.p1_area, denom) - (p3_only + p2_only))

    p3_s = p3_only / denom
    p2_s = p2_only / denom
    p1_s = p1_only / denom
    unclassified = validate_mutually_exclusive_hazard_shares(
        p3_s,
        p2_s,
        p1_s,
        stage=HazardClassificationStage.MUTUALLY_EXCLUSIVE_CLASSIFIED,
        priority_rule=priority_rule,
    )
    return MutuallyExclusiveFloodShares(
        p3_share=p3_s,
        p2_only_share=p2_s,
        p1_only_share=p1_s,
        unclassified_share=unclassified,
        priority_rule=priority_rule,
        normalization_area=denom,
        boundary_vintage_excess=cum.boundary_vintage_excess,
    )


def validate_mutually_exclusive_landslide_areas(
    p4_area: float,
    p3_area: float,
    p2_area: float,
    p1_area: float,
    aa_area: float,
    total_area: float,
    *,
    tolerance_ratio: float = 0.01,
) -> float:
    """Validate natively mutually exclusive ISPRA IdroGEO landslide hazard areas (P4/P3/P2/P1/AA).

    Kept strictly separate from hydraulic flood classes (which are cumulative). Returns the
    unclassified (non-landslide) area share in [0, 1].
    """
    if not math.isfinite(total_area) or total_area <= 0.0:
        raise CrosswalkConservationError("total_area must be finite and strictly positive.")
    parts = {"P4": p4_area, "P3": p3_area, "P2": p2_area, "P1": p1_area, "AA": aa_area}
    for label, val in parts.items():
        if not math.isfinite(val) or val < 0.0:
            raise CrosswalkConservationError(
                f"Invalid landslide area for {label}: {val} (must be finite and >= 0)."
            )
    total_landslide = sum(parts.values())
    if total_landslide > total_area * (1.0 + tolerance_ratio):
        raise CrosswalkConservationError(
            f"Landslide mutually exclusive classes exceed total_area: "
            f"sum={total_landslide:.3f} > total_area={total_area:.3f}."
        )
    return max(0.0, 1.0 - min(1.0, total_landslide / total_area))


@dataclass(frozen=True)
class MaupSensitivityReport:
    """Quantifies MAUP sensitivity explicitly distinguishing scale, zoning, and weighting effects."""

    dimension: MaupDimension
    primary_spec: str
    alternative_spec: str
    n_units: int
    max_abs_rel_diff: float
    mean_abs_rel_diff: float
    flagged_units: tuple[str, ...]
    exceeds_threshold: bool


def evaluate_maup_sensitivity(
    primary_values: Mapping[str, float],
    alternative_values: Mapping[str, float],
    *,
    dimension: MaupDimension,
    primary_spec: str,
    alternative_spec: str,
    max_relative_divergence: float = 0.10,
    zero_floor: float = 1e-12,
) -> MaupSensitivityReport:
    """Measure MAUP sensitivity across scale, zoning, or crosswalk weighting variable."""
    if not primary_spec.strip() or not alternative_spec.strip():
        raise GovernanceViolationError("MAUP primary_spec and alternative_spec must be non-empty.")
    if primary_spec == alternative_spec:
        raise GovernanceViolationError("MAUP comparison requires two distinct specifications.")
    if not primary_values or set(primary_values.keys()) != set(alternative_values.keys()):
        raise CrosswalkConservationError(
            "MAUP sensitivity requires non-empty primary and alternative mappings with identical unit keys."
        )
    rel_diffs: list[float] = []
    flagged: list[str] = []
    for unit_id in sorted(primary_values.keys()):
        p_val = primary_values[unit_id]
        a_val = alternative_values[unit_id]
        if not (math.isfinite(p_val) and math.isfinite(a_val)):
            raise CrosswalkConservationError(
                f"Non-finite value in MAUP comparison for unit '{unit_id}'."
            )
        denom = max(abs(p_val), abs(a_val), zero_floor)
        rel_diff = abs(p_val - a_val) / denom
        rel_diffs.append(rel_diff)
        if rel_diff > max_relative_divergence:
            flagged.append(unit_id)

    max_diff = max(rel_diffs)
    mean_diff = sum(rel_diffs) / len(rel_diffs)
    return MaupSensitivityReport(
        dimension=dimension,
        primary_spec=primary_spec,
        alternative_spec=alternative_spec,
        n_units=len(rel_diffs),
        max_abs_rel_diff=max_diff,
        mean_abs_rel_diff=mean_diff,
        flagged_units=tuple(flagged),
        exceeds_threshold=bool(flagged),
    )


@dataclass(frozen=True)
class HydrometeoAdmissibilityCriteria:
    """Variable-specific admissibility thresholds (nominal 20y duration alone is insufficient)."""

    variable_type: HydrometeoVariableType
    min_duration_years: float
    max_missing_pct: float
    max_contiguous_gap_days: int
    min_stations: int
    require_spatial_distribution: bool = True
    require_hydrological_representativeness: bool = True
    require_metadata_change_audit: bool = True

    @classmethod
    def from_yaml_config(
        cls,
        model_config_path: Path,
        variable_type: HydrometeoVariableType,
    ) -> HydrometeoAdmissibilityCriteria:
        cfg = yaml.safe_load(model_config_path.read_text(encoding="utf-8"))
        sec = cfg["hydrometeo_admissibility"][variable_type.value]
        return cls(
            variable_type=variable_type,
            min_duration_years=float(sec["min_duration_years"]),
            max_missing_pct=float(sec["max_missing_pct"]),
            max_contiguous_gap_days=int(sec["max_contiguous_gap_days"]),
            min_stations=int(sec["min_stations"]),
            require_spatial_distribution=bool(sec["require_spatial_distribution"]),
            require_hydrological_representativeness=bool(
                sec["require_hydrological_representativeness"]
            ),
            require_metadata_change_audit=bool(sec["require_metadata_change_audit"]),
        )


@dataclass(frozen=True)
class HydrometeoNetworkAssessment:
    """Auditable admissibility assessment for a pilot subbasin's precipitation or discharge network."""

    subbasin_id: str
    variable_type: HydrometeoVariableType
    duration_years: float
    missing_pct: float
    max_contiguous_gap_days: int
    n_stations: int
    spatial_distribution_ok: bool
    hydrological_representativeness_ok: bool
    metadata_changes_documented: bool
    missing_states: tuple[ExplicitMissingState, ...] = field(default_factory=tuple)

    def evaluate_admissibility(
        self, criteria: HydrometeoAdmissibilityCriteria
    ) -> tuple[bool, list[str]]:
        if criteria.variable_type is not self.variable_type:
            raise GovernanceViolationError(
                f"Criteria mismatch: {criteria.variable_type.value} vs {self.variable_type.value}."
            )
        failures: list[str] = []
        if self.duration_years < criteria.min_duration_years:
            failures.append(
                f"duration {self.duration_years:.1f}y < {criteria.min_duration_years:.1f}y"
            )
        if not math.isfinite(self.missing_pct) or self.missing_pct > criteria.max_missing_pct:
            failures.append(
                f"missing_pct {self.missing_pct:.2f}% > {criteria.max_missing_pct:.2f}%"
            )
        if self.max_contiguous_gap_days > criteria.max_contiguous_gap_days:
            failures.append(
                f"max_contiguous_gap {self.max_contiguous_gap_days}d > "
                f"{criteria.max_contiguous_gap_days}d"
            )
        if self.n_stations < criteria.min_stations:
            failures.append(f"n_stations {self.n_stations} < {criteria.min_stations}")
        if criteria.require_spatial_distribution and not self.spatial_distribution_ok:
            failures.append("spatial_distribution_ok is False")
        if (
            criteria.require_hydrological_representativeness
            and not self.hydrological_representativeness_ok
        ):
            failures.append("hydrological_representativeness_ok is False")
        if criteria.require_metadata_change_audit and not self.metadata_changes_documented:
            failures.append("station relocations/instrument changes not audited")
        return (len(failures) == 0, failures)


def assert_drivers_validated_for_aggregation(
    driver_statuses: dict[str, ValidationStatus],
    required_drivers: Iterable[str],
    *,
    allow_pilot: bool = False,
) -> None:
    """Block aggregation unless every required driver has passed validation."""
    allowed = (
        {ValidationStatus.EMPIRICALLY_VALIDATED, ValidationStatus.PILOT_VALIDATED}
        if allow_pilot
        else {ValidationStatus.EMPIRICALLY_VALIDATED}
    )
    unvalidated = [
        driver
        for driver in required_drivers
        if driver_statuses.get(driver, ValidationStatus.UNVALIDATED) not in allowed
    ]
    if unvalidated:
        raise UnvalidatedDriverError(
            "Aggregation blocked: unvalidated drivers present -> " + ", ".join(sorted(unvalidated))
        )
