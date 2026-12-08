"""Programmatic data contracts enforcing Gate 1.3 (Linea A) source separation and non-aggregation.

These contracts enforce four distinct governance levels at runtime:
  1. ABSOLUTE_INCOMPATIBILITY — cannot be resolved by geometric or CRS transforms;
  2. DIRECT_JOIN_INCOMPATIBILITY — mismatched geographic granularity (requires Gate 2 crosswalk);
  3. CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED — mismatched native CRS (requires an explicit,
     recorded, library-verified ExplicitCrsTransformRecord, including IGNF:ETRS89LAEA vs EPSG:3035);
  4. SCIENTIFICALLY_UNAPPROVED_DEFERRED — operations blocked until later governance gates.

Fail-closed rule: any source not registered in config/gate13_semantic_registry.yaml is NEVER
treated as compatible by default and always raises SemanticContractError.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

DEFAULT_GATE13_REGISTRY_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "gate13_semantic_registry.yaml"
)


class CompatibilityTier(str, Enum):
    """Four-level taxonomy separating absolute, granularity, CRS, and scientific-gate blocks."""

    ABSOLUTE_INCOMPATIBILITY = "ABSOLUTE_INCOMPATIBILITY"
    DIRECT_JOIN_INCOMPATIBILITY = "DIRECT_JOIN_INCOMPATIBILITY"
    CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED = "CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED"
    SCIENTIFICALLY_UNAPPROVED_DEFERRED = "SCIENTIFICALLY_UNAPPROVED_DEFERRED"


class SemanticContractError(ValueError):
    """Raised when a procedure violates Gate 1.3 source semantics, units, CRS, or compatibility."""

    def __init__(
        self,
        message: str,
        *,
        tier: CompatibilityTier | None = None,
        rule_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.tier = tier
        self.rule_id = rule_id


class DeferredOperationError(PermissionError):
    """Raised when a procedure attempts an operation explicitly deferred until later gates."""

    def __init__(self, message: str, *, operation_id: str) -> None:
        super().__init__(message)
        self.operation_id = operation_id
        self.tier = CompatibilityTier.SCIENTIFICALLY_UNAPPROVED_DEFERRED


@dataclass(frozen=True)
class ExplicitCrsTransformRecord:
    """Explicit, recorded, and library-verified CRS transformation metadata."""

    source_key: str
    from_crs: str
    to_crs: str
    transform_method: str
    axis_order_policy: str
    recorded_in_registry_or_manifest: bool
    library_verified: bool

    def __post_init__(self) -> None:
        if not self.source_key.strip() or not self.from_crs.strip() or not self.to_crs.strip():
            raise SemanticContractError(
                "ExplicitCrsTransformRecord requires non-empty source_key, from_crs, and to_crs.",
                tier=CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED,
            )
        if not self.transform_method.strip() or not self.axis_order_policy.strip():
            raise SemanticContractError(
                "ExplicitCrsTransformRecord requires explicit transform_method and axis_order_policy.",
                tier=CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED,
            )
        if not self.recorded_in_registry_or_manifest:
            raise SemanticContractError(
                f"CRS transform for {self.source_key!r} ({self.from_crs} -> {self.to_crs}) "
                f"must be recorded in a manifest or transformation registry.",
                tier=CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED,
            )
        if not self.library_verified:
            raise SemanticContractError(
                f"CRS transform for {self.source_key!r} ({self.from_crs} -> {self.to_crs}) "
                f"must be verified by the geospatial library (e.g., pyproj/rasterio).",
                tier=CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED,
            )


@dataclass(frozen=True)
class VariableSpec:
    """Single variable definition inside a Gate 1.3 source profile."""

    name: str
    description: str
    measurement_unit: str
    statistical_nature: str


@dataclass(frozen=True)
class SourceSemanticProfile:
    """Immutable semantic contract for one registered Gate 1.3 dataset group."""

    source_key: str
    source_id: str
    display_name: str
    semantic_domain: str
    epistemic_class: str
    geographic_unit: str
    native_crs: str
    target_metric_crs: str
    crs_verification_note: str
    spatial_resolution: str
    temporal_coverage: str
    spatial_coverage: str
    manifests: tuple[str, ...]
    variables: tuple[VariableSpec, ...]
    allowed_uses: frozenset[str]
    forbidden_inferences: frozenset[str]


@dataclass(frozen=True)
class LimitationEntry:
    """Explicit limit stating what cannot be inferred from a source."""

    limitation_id: str
    source_key: str
    statement: str
    hard_boundary: str


@dataclass(frozen=True)
class IncompatibilityRule:
    """Symmetric prohibition on direct aggregation, joining, or substitution between two sources."""

    incompatibility_id: str
    compatibility_tier: CompatibilityTier
    source_a: str
    source_b: str
    forbidden_operations: frozenset[str]
    reason: str
    prerequisite: str

    def matches_pair(self, first: str, second: str) -> bool:
        """Return True iff the rule governs the unordered pair {first, second}."""
        return {first, second} == {self.source_a, self.source_b}


@dataclass(frozen=True)
class DeferredOperation:
    """Operation explicitly blocked until specified governance gates are approved."""

    operation_id: str
    status: str
    compatibility_tier: CompatibilityTier
    category: str
    description: str
    blocked_until_gates: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class Gate13SemanticRegistry:
    """Executable representation of config/gate13_semantic_registry.yaml."""

    schema_version: str
    gate_id: str
    baseline_freeze_commit: str
    technical_audit_commit: str
    dataset_verified_count: int
    dataset_total_count: int
    scientific_data_or_model_approved: bool
    sources: dict[str, SourceSemanticProfile]
    limitations: tuple[LimitationEntry, ...]
    incompatibilities: tuple[IncompatibilityRule, ...]
    deferred_operations: dict[str, DeferredOperation]

    def get_source(self, source_key: str) -> SourceSemanticProfile:
        """Return the semantic profile for source_key or fail closed with SemanticContractError."""
        if not isinstance(source_key, str) or source_key not in self.sources:
            raise SemanticContractError(
                f"Unknown or unregistered Gate 1.3 source_key {source_key!r}: "
                f"unregistered sources are never compatible by default "
                f"(registered={sorted(self.sources)}).",
                tier=CompatibilityTier.ABSOLUTE_INCOMPATIBILITY,
            )
        return self.sources[source_key]

    def assert_use_allowed(self, source_key: str, proposed_use: str) -> None:
        """Enforce that proposed_use is explicitly allowed and never in forbidden_inferences."""
        profile = self.get_source(source_key)
        if proposed_use in profile.forbidden_inferences:
            raise SemanticContractError(
                f"Forbidden inference {proposed_use!r} attempted on source {source_key!r} "
                f"(domain={profile.semantic_domain}, unit={profile.geographic_unit}).",
                tier=CompatibilityTier.ABSOLUTE_INCOMPATIBILITY,
            )
        if proposed_use not in profile.allowed_uses:
            raise SemanticContractError(
                f"Unapproved use {proposed_use!r} for source {source_key!r}; "
                f"allowed_uses={sorted(profile.allowed_uses)}.",
                tier=CompatibilityTier.ABSOLUTE_INCOMPATIBILITY,
            )

    def assert_sources_compatible(
        self,
        source_a: str,
        source_b: str,
        operation: str,
    ) -> None:
        """Symmetrically block incompatible source pairs and fail closed on unknown sources."""
        # Fail-closed check runs FIRST so unknown sources are never compatible (even with themselves)
        self.get_source(source_a)
        self.get_source(source_b)
        if not isinstance(operation, str) or not operation.strip():
            raise SemanticContractError(
                "Operation name must be a non-empty string.",
                tier=CompatibilityTier.ABSOLUTE_INCOMPATIBILITY,
            )
        if source_a == source_b:
            return
        for rule in self.incompatibilities:
            if rule.matches_pair(source_a, source_b) and operation in rule.forbidden_operations:
                raise SemanticContractError(
                    f"Blocked incompatible operation {operation!r} between {source_a!r} and "
                    f"{source_b!r} [{rule.incompatibility_id} | {rule.compatibility_tier.value}]: "
                    f"{rule.reason} Prerequisite: {rule.prerequisite}",
                    tier=rule.compatibility_tier,
                    rule_id=rule.incompatibility_id,
                )

    def assert_direct_spatial_or_tabular_join_allowed(
        self,
        source_a: str,
        source_b: str,
        *,
        crs_transforms: Sequence[ExplicitCrsTransformRecord] = (),
        matching_codes_or_names: bool = False,
    ) -> None:
        """Enforce incompatibilities, geographic granularity parity, and explicit CRS transforms.

        Note: matching_codes_or_names (e.g. overlapping province/municipality labels) NEVER
        authorizes a direct join across mismatched geographic units, and an ExplicitCrsTransformRecord
        NEVER overrides an ABSOLUTE_INCOMPATIBILITY or DIRECT_JOIN_INCOMPATIBILITY.
        """
        _ = matching_codes_or_names  # Explicitly ignored: code/name coincidence never bypasses granularity
        prof_a = self.get_source(source_a)
        prof_b = self.get_source(source_b)

        # 1. Explicit semantic/structural incompatibilities checked first (cannot be bypassed by CRS)
        for op in ("direct_tabular_join", "direct_aggregation", "direct_spatial_allocation"):
            self.assert_sources_compatible(source_a, source_b, op)

        # 2. Strict geographic granularity parity
        if prof_a.geographic_unit != prof_b.geographic_unit:
            raise SemanticContractError(
                f"Direct join blocked between mismatched geographic units: "
                f"{source_a!r} ({prof_a.geographic_unit}) vs "
                f"{source_b!r} ({prof_b.geographic_unit}). "
                f"Code or name coincidence never authorizes direct joins; a validated Gate 2 "
                f"crosswalk is required.",
                tier=CompatibilityTier.DIRECT_JOIN_INCOMPATIBILITY,
            )

        # 3. Native CRS parity or explicit, recorded, library-verified CRS transformation
        spatial_a = not prof_a.native_crs.startswith("NONE_")
        spatial_b = not prof_b.native_crs.startswith("NONE_")
        if spatial_a and spatial_b:
            eff_crs_a = self._resolve_effective_crs(prof_a, crs_transforms)
            eff_crs_b = self._resolve_effective_crs(prof_b, crs_transforms)
            if eff_crs_a != eff_crs_b:
                raise SemanticContractError(
                    f"Direct spatial overlay blocked between differing CRS: "
                    f"{source_a!r} ({eff_crs_a}) vs {source_b!r} ({eff_crs_b}). "
                    f"Provide explicit, recorded, library-verified ExplicitCrsTransformRecord "
                    f"instances aligning both sources to {prof_a.target_metric_crs} "
                    f"(never presume IGNF:ETRS89LAEA == EPSG:3035).",
                    tier=CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED,
                )

    def _resolve_effective_crs(
        self,
        profile: SourceSemanticProfile,
        crs_transforms: Sequence[ExplicitCrsTransformRecord],
    ) -> str:
        """Return effective CRS after validating any explicit transform record for profile."""
        matching = [t for t in crs_transforms if t.source_key == profile.source_key]
        if not matching:
            return profile.native_crs
        if len(matching) > 1:
            raise SemanticContractError(
                f"Multiple conflicting CRS transform records supplied for {profile.source_key!r}.",
                tier=CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED,
            )
        rec = matching[0]
        if rec.from_crs != profile.native_crs:
            raise SemanticContractError(
                f"CRS transform from_crs={rec.from_crs!r} does not match registered native_crs="
                f"{profile.native_crs!r} for {profile.source_key!r}.",
                tier=CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED,
            )
        if rec.to_crs != profile.target_metric_crs:
            raise SemanticContractError(
                f"CRS transform to_crs={rec.to_crs!r} does not match required target_metric_crs="
                f"{profile.target_metric_crs!r} for {profile.source_key!r}.",
                tier=CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED,
            )
        return rec.to_crs

    def assert_operation_not_deferred(self, operation_id: str) -> None:
        """Raise DeferredOperationError with zero fallback if operation_id is deferred/blocked."""
        if not isinstance(operation_id, str) or operation_id not in self.deferred_operations:
            raise SemanticContractError(
                f"Unknown operation_id {operation_id!r}: unregistered operations are never "
                f"implicitly authorized (registered_deferred={sorted(self.deferred_operations)}).",
                tier=CompatibilityTier.SCIENTIFICALLY_UNAPPROVED_DEFERRED,
            )
        op = self.deferred_operations[operation_id]
        if op.status == "DEFERRED_BLOCKED":
            raise DeferredOperationError(
                f"Operation {operation_id!r} is DEFERRED_BLOCKED "
                f"(blocked_until_gates={list(op.blocked_until_gates)}): {op.reason}",
                operation_id=operation_id,
            )


def load_gate13_semantic_registry(
    registry_path: Path | None = None,
) -> Gate13SemanticRegistry:
    """Load, validate, and return the immutable Gate 1.3 semantic registry."""
    path = registry_path or DEFAULT_GATE13_REGISTRY_PATH
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))

    gov = raw["governance_status"]
    sources: dict[str, SourceSemanticProfile] = {}
    for key, spec in raw["sources"].items():
        allowed = frozenset(spec["allowed_uses"])
        forbidden = frozenset(spec["forbidden_inferences"])
        overlap = allowed & forbidden
        if overlap:
            raise SemanticContractError(
                f"Source {key!r} lists overlapping allowed/forbidden entries: {sorted(overlap)}"
            )
        variables = tuple(
            VariableSpec(
                name=v["name"],
                description=v["description"],
                measurement_unit=v["measurement_unit"],
                statistical_nature=v["statistical_nature"],
            )
            for v in spec["variables"]
        )
        sources[key] = SourceSemanticProfile(
            source_key=key,
            source_id=spec["source_id"],
            display_name=spec["display_name"],
            semantic_domain=spec["semantic_domain"],
            epistemic_class=spec["epistemic_class"],
            geographic_unit=spec["geographic_unit"],
            native_crs=spec["native_crs"],
            target_metric_crs=spec["target_metric_crs"],
            crs_verification_note=spec["crs_verification_note"],
            spatial_resolution=spec["spatial_resolution"],
            temporal_coverage=spec["temporal_coverage"],
            spatial_coverage=spec["spatial_coverage"],
            manifests=tuple(spec["manifests"]),
            variables=variables,
            allowed_uses=allowed,
            forbidden_inferences=forbidden,
        )

    limitations = tuple(
        LimitationEntry(
            limitation_id=item["limitation_id"],
            source_key=item["source_key"],
            statement=item["statement"],
            hard_boundary=item["hard_boundary"],
        )
        for item in raw["limitations_registry"]
    )
    for lim in limitations:
        if lim.source_key not in sources:
            raise SemanticContractError(
                f"Limitation {lim.limitation_id!r} references unknown source_key {lim.source_key!r}"
            )

    incompatibilities = tuple(
        IncompatibilityRule(
            incompatibility_id=item["incompatibility_id"],
            compatibility_tier=CompatibilityTier(item["compatibility_tier"]),
            source_a=item["source_a"],
            source_b=item["source_b"],
            forbidden_operations=frozenset(item["forbidden_operations"]),
            reason=item["reason"],
            prerequisite=item["prerequisite"],
        )
        for item in raw["incompatibilities_matrix"]
    )
    for rule in incompatibilities:
        if rule.source_a not in sources or rule.source_b not in sources:
            raise SemanticContractError(
                f"Incompatibility {rule.incompatibility_id!r} references unknown source(s): "
                f"{rule.source_a!r}, {rule.source_b!r}"
            )

    deferred_operations = {
        op_id: DeferredOperation(
            operation_id=op_id,
            status=spec["status"],
            compatibility_tier=CompatibilityTier(spec["compatibility_tier"]),
            category=spec["category"],
            description=spec["description"],
            blocked_until_gates=tuple(spec["blocked_until_gates"]),
            reason=spec["reason"],
        )
        for op_id, spec in raw["deferred_operations_registry"].items()
    }

    return Gate13SemanticRegistry(
        schema_version=str(raw["schema_version"]),
        gate_id=str(raw["gate_id"]),
        baseline_freeze_commit=str(raw["baseline_freeze_commit"]),
        technical_audit_commit=str(raw["technical_audit_commit"]),
        dataset_verified_count=int(gov["dataset_verified_count"]),
        dataset_total_count=int(gov["dataset_total_count"]),
        scientific_data_or_model_approved=bool(gov["scientific_data_or_model_approved"]),
        sources=sources,
        limitations=limitations,
        incompatibilities=incompatibilities,
        deferred_operations=deferred_operations,
    )
