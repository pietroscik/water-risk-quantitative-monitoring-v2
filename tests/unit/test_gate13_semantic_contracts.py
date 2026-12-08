"""Unit and contract tests for Gate 1.3 (Linea A) semantic registry, runtime guards, and docs."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest
import yaml

from water_risk.validation.semantic_contracts import (
    CompatibilityTier,
    DeferredOperationError,
    ExplicitCrsTransformRecord,
    Gate13SemanticRegistry,
    SemanticContractError,
    load_gate13_semantic_registry,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
MODEL_CONFIG_YAML = REPO_ROOT / "config" / "model_config.yaml"
GATE13_DOC = REPO_ROOT / "docs" / "audits" / "PHASE1_GATE13_SEMANTIC_CONSOLIDATION.md"


def test_gate13_registry_aligns_with_governance_and_committed_manifests() -> None:
    """Registry must preserve 0/22 verified, scientific_approved=false, and real committed manifests."""
    reg = load_gate13_semantic_registry()
    sources_cfg = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"]
    model_cfg = yaml.safe_load(MODEL_CONFIG_YAML.read_text(encoding="utf-8"))

    assert reg.dataset_verified_count == 0
    assert reg.dataset_total_count == len(sources_cfg) == 22
    assert reg.scientific_data_or_model_approved is False
    assert model_cfg["scientific_data_or_model_approved"] is False

    expected_territorial = {
        "corine_clc2018",
        "ispra_consumo_suolo_tables",
        "ispra_raster_class_111",
        "istat_census_2021_and_popres",
        "istat_asia_ul",
        "ade_catasto_2025",
    }
    assert expected_territorial.issubset(set(reg.sources))

    for key, profile in reg.sources.items():
        assert profile.source_id in sources_cfg, f"{key} references unknown source_id"
        assert len(profile.manifests) >= 1
        assert len(profile.variables) >= 1
        assert profile.crs_verification_note.strip()
        for rel_manifest in profile.manifests:
            mpath = REPO_ROOT / rel_manifest
            assert mpath.is_file(), f"Missing manifest referenced by {key}: {rel_manifest}"
            payload = json.loads(mpath.read_text(encoding="utf-8"))
            assert payload["source_id"] == profile.source_id
            assert payload["epistemic_class"] == profile.epistemic_class


def test_control1_incompatibility_symmetry_holds_exhaustively() -> None:
    """Control 1: assert_sources_compatible(A, B, op) and (B, A, op) must always have identical outcome."""
    reg = load_gate13_semantic_registry()
    all_ops = sorted({op for rule in reg.incompatibilities for op in rule.forbidden_operations})
    assert len(all_ops) >= 10

    for src_a, src_b in itertools.combinations(sorted(reg.sources), 2):
        for op in all_ops:
            err_ab: SemanticContractError | None = None
            err_ba: SemanticContractError | None = None
            try:
                reg.assert_sources_compatible(src_a, src_b, op)
            except SemanticContractError as exc:
                err_ab = exc
            try:
                reg.assert_sources_compatible(src_b, src_a, op)
            except SemanticContractError as exc:
                err_ba = exc

            assert (err_ab is None) == (err_ba is None), (
                f"Asymmetry detected for ({src_a}, {src_b}, {op}): ab={err_ab}, ba={err_ba}"
            )
            if err_ab is not None and err_ba is not None:
                assert err_ab.rule_id == err_ba.rule_id
                assert err_ab.tier == err_ba.tier


def test_control2_crs_mismatch_blocked_and_requires_explicit_recorded_transform() -> None:
    """Control 2: differing native CRS (incl. IGNF:ETRS89LAEA vs EPSG:3035) must require recorded transform."""
    reg = load_gate13_semantic_registry()

    # Build a synthetic same-unit registry slice containing IGNF:ETRS89LAEA and EPSG:3035 spatial layers
    # to isolate the pure CRS check from granularity blocks.
    p_ignf = reg.get_source("ispra_raster_class_111")
    p_3035 = reg.get_source("ispra_flood_v5")
    same_unit_ignf = type(p_ignf)(**{**p_ignf.__dict__, "geographic_unit": p_3035.geographic_unit})
    crs_test_reg = Gate13SemanticRegistry(
        schema_version=reg.schema_version,
        gate_id=reg.gate_id,
        baseline_freeze_commit=reg.baseline_freeze_commit,
        technical_audit_commit=reg.technical_audit_commit,
        dataset_verified_count=reg.dataset_verified_count,
        dataset_total_count=reg.dataset_total_count,
        scientific_data_or_model_approved=reg.scientific_data_or_model_approved,
        sources={
            "ispra_raster_class_111": same_unit_ignf,
            "ispra_flood_v5": p_3035,
        },
        limitations=(),
        incompatibilities=(),
        deferred_operations=reg.deferred_operations,
    )

    # Without an explicit recorded CRS transform, IGNF:ETRS89LAEA vs EPSG:3035 MUST fail
    with pytest.raises(SemanticContractError) as exc_info:
        crs_test_reg.assert_direct_spatial_or_tabular_join_allowed(
            "ispra_raster_class_111", "ispra_flood_v5"
        )
    assert exc_info.value.tier == CompatibilityTier.CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED

    # Unrecorded or unverified transform records MUST fail at construction
    with pytest.raises(SemanticContractError):
        ExplicitCrsTransformRecord(
            source_key="ispra_raster_class_111",
            from_crs="IGNF:ETRS89LAEA",
            to_crs="EPSG:3035",
            transform_method="rasterio.warp.reproject",
            axis_order_policy="always_xy=True",
            recorded_in_registry_or_manifest=False,
            library_verified=True,
        )
    with pytest.raises(SemanticContractError):
        ExplicitCrsTransformRecord(
            source_key="ispra_raster_class_111",
            from_crs="IGNF:ETRS89LAEA",
            to_crs="EPSG:3035",
            transform_method="rasterio.warp.reproject",
            axis_order_policy="always_xy=True",
            recorded_in_registry_or_manifest=True,
            library_verified=False,
        )

    # Explicit, recorded, library-verified transform resolves ONLY the CRS mismatch on compatible units
    valid_rec = ExplicitCrsTransformRecord(
        source_key="ispra_raster_class_111",
        from_crs="IGNF:ETRS89LAEA",
        to_crs="EPSG:3035",
        transform_method="pyproj.Transformer(always_xy=True)",
        axis_order_policy="always_xy=True (IGNF EN -> EPSG:3035 EN canonical)",
        recorded_in_registry_or_manifest=True,
        library_verified=True,
    )
    crs_test_reg.assert_direct_spatial_or_tabular_join_allowed(
        "ispra_raster_class_111", "ispra_flood_v5", crs_transforms=[valid_rec]
    )

    # Crucial governance distinction: a valid CRS transform NEVER overrides ABSOLUTE or DIRECT_JOIN blocks
    with pytest.raises(SemanticContractError) as exc_abs:
        reg.assert_direct_spatial_or_tabular_join_allowed(
            "ade_catasto_2025", "ispra_raster_class_111", crs_transforms=[valid_rec]
        )
    assert exc_abs.value.tier == CompatibilityTier.ABSOLUTE_INCOMPATIBILITY


def test_control2_pyproj_verifies_ignf_etrs89laea_is_not_identical_to_epsg3035() -> None:
    """When pyproj is installed, verify empirically that IGNF:ETRS89LAEA != EPSG:3035 (opposite axes)."""
    pyproj = pytest.importorskip("pyproj")
    crs_ignf = pyproj.CRS.from_user_input("IGNF:ETRS89LAEA")
    crs_3035 = pyproj.CRS.from_epsg(3035)
    assert crs_ignf.to_authority() == ("IGNF", "ETRS89LAEA")
    assert crs_3035.to_authority() == ("EPSG", "3035")
    assert crs_ignf.equals(crs_3035) is False
    assert [a.direction for a in crs_ignf.axis_info] == ["east", "north"]
    assert [a.direction for a in crs_3035.axis_info] == ["north", "east"]


def test_control3_granularity_blocks_lau_basin_and_province_municipality_direct_joins() -> None:
    """Control 3: province-municipality and LAU-basin joins fail even with matching codes or names."""
    reg = load_gate13_semantic_registry()

    mismatched_granularity_pairs = [
        ("ade_catasto_2025", "istat_asia_ul"),  # NUTS3 x Cap/NonCap vs LAU
        ("ade_catasto_2025", "istat_census_2021_and_popres"),  # NUTS3 x Cap/NonCap vs SEZ21/LAU
        ("ispra_consumo_suolo_tables", "ispra_flood_v5"),  # LAU vs Basin/Hazard polygon
        ("istat_asia_ul", "ispra_flood_v5"),  # LAU vs Basin/Hazard polygon
        ("istat_census_2021_and_popres", "istat_asia_ul"),  # SEZ21/LAU vs LAU (also ABSOLUTE)
        ("ispra_raster_class_111", "ispra_consumo_suolo_tables"),  # 10m pixel vs LAU
    ]
    for src_a, src_b in mismatched_granularity_pairs:
        with pytest.raises(SemanticContractError) as exc_ab:
            reg.assert_direct_spatial_or_tabular_join_allowed(
                src_a, src_b, matching_codes_or_names=True
            )
        assert exc_ab.value.tier in {
            CompatibilityTier.DIRECT_JOIN_INCOMPATIBILITY,
            CompatibilityTier.ABSOLUTE_INCOMPATIBILITY,
        }
        # Verify reverse direction also fails
        with pytest.raises(SemanticContractError):
            reg.assert_direct_spatial_or_tabular_join_allowed(
                src_b, src_a, matching_codes_or_names=True
            )


def test_control4_all_deferred_operations_fail_closed_without_fallback() -> None:
    """Control 4: every DEFERRED_BLOCKED op raises DeferredOperationError; unknown ops fail closed."""
    reg = load_gate13_semantic_registry()
    required_deferred = {
        "LAU_TO_SUBBASIN_CROSSWALK",
        "ASIA_PRODUCTIVE_DISAGGREGATION",
        "ECONOMIC_AND_INSURED_VALUE_ESTIMATION",
        "MULTI_HAZARD_AND_RISK_AGGREGATION",
        "LOSS_MODELING_AAL_VAR_TVAR_JRC",
    }
    assert required_deferred.issubset(set(reg.deferred_operations))

    for op_id in reg.deferred_operations:
        with pytest.raises(DeferredOperationError) as exc_info:
            reg.assert_operation_not_deferred(op_id)
        assert exc_info.value.operation_id == op_id
        assert exc_info.value.tier == CompatibilityTier.SCIENTIFICALLY_UNAPPROVED_DEFERRED

    # Unregistered operations must never pass implicitly
    with pytest.raises(SemanticContractError) as exc_unknown:
        reg.assert_operation_not_deferred("UNREGISTERED_IMPLICIT_MODELING_OP")
    assert exc_unknown.value.tier == CompatibilityTier.SCIENTIFICALLY_UNAPPROVED_DEFERRED


def test_control5_unknown_sources_are_never_compatible_by_default() -> None:
    """Control 5: contracts fail closed whenever any source is missing from the registry."""
    reg = load_gate13_semantic_registry()
    unknown = "unregistered_external_dataset_x"

    with pytest.raises(SemanticContractError):
        reg.get_source(unknown)
    with pytest.raises(SemanticContractError):
        reg.assert_use_allowed(unknown, "territorial_context_description")
    with pytest.raises(SemanticContractError):
        reg.assert_sources_compatible(unknown, "istat_asia_ul", "direct_tabular_join")
    with pytest.raises(SemanticContractError):
        reg.assert_sources_compatible("istat_asia_ul", unknown, "direct_tabular_join")
    with pytest.raises(SemanticContractError):
        reg.assert_sources_compatible(unknown, unknown, "direct_tabular_join")
    with pytest.raises(SemanticContractError):
        reg.assert_direct_spatial_or_tabular_join_allowed(unknown, "istat_asia_ul")
    with pytest.raises(SemanticContractError):
        reg.assert_direct_spatial_or_tabular_join_allowed("istat_asia_ul", unknown)


def test_allowed_uses_and_forbidden_inferences_and_doc_alignment() -> None:
    """Verify allowed vs forbidden inferences and documentary alignment across all 4 registries."""
    reg = load_gate13_semantic_registry()

    # Allowed documentary/context uses succeed
    reg.assert_use_allowed("corine_clc2018", "territorial_context_description")
    reg.assert_use_allowed("ispra_consumo_suolo_tables", "municipal_land_consumption_context")
    reg.assert_use_allowed("ispra_raster_class_111", "permanent_building_footprint_mapping")
    reg.assert_use_allowed("istat_census_2021_and_popres", "residential_and_demographic_exposure_inventory")
    reg.assert_use_allowed("istat_asia_ul", "municipal_productive_stock_inventory")
    reg.assert_use_allowed("ade_catasto_2025", "provincial_cadastral_stock_context")

    # Core forbidden inferences fail with ABSOLUTE_INCOMPATIBILITY
    for source_key, forbidden_use in (
        ("corine_clc2018", "individual_enterprise_identification"),
        ("ispra_consumo_suolo_tables", "automatic_equivalence_to_basin_consumed_area"),
        ("ispra_raster_class_111", "representation_of_total_land_consumption"),
        ("ispra_raster_class_111", "implicit_crs_equivalence_with_epsg3035"),
        ("istat_census_2021_and_popres", "productive_unit_or_asia_employment_allocation"),
        ("istat_asia_ul", "sub_municipal_or_basin_disaggregation_before_gate2"),
        ("ade_catasto_2025", "market_value_or_reconstruction_cost_estimation"),
        ("ispra_flood_v5", "hydrological_dryness_or_zero_risk_from_000_faces"),
    ):
        with pytest.raises(SemanticContractError) as exc_info:
            reg.assert_use_allowed(source_key, forbidden_use)
        assert exc_info.value.tier == CompatibilityTier.ABSOLUTE_INCOMPATIBILITY

    # Documentary consolidation must list every source, limitation, incompatibility, deferred op, and tier
    assert GATE13_DOC.is_file()
    text = GATE13_DOC.read_text(encoding="utf-8")
    for tier in CompatibilityTier:
        assert tier.value in text
    for source_key in reg.sources:
        assert f"`{source_key}`" in text
    for lim in reg.limitations:
        assert f"`{lim.limitation_id}`" in text
    for rule in reg.incompatibilities:
        assert f"`{rule.incompatibility_id}`" in text
    for op_id in reg.deferred_operations:
        assert f"`{op_id}`" in text
