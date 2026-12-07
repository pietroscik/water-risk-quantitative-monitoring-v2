"""Automated verification of Phase 0 architectural gates for water-risk-quantitative-monitoring-v2."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from water_risk.contracts import (
    HISTORICAL_DEPRECATED_DISTRICT_IDS,
    OFFICIAL_ITALIAN_DISTRICT_IDS,
    CoverageThresholds,
    CrosswalkWeightBasis,
    EpistemicClass,
    GeographicHierarchyRelation,
    GovernanceViolationError,
    HydrometeoAdmissibilityCriteria,
    HydrometeoVariableType,
    ManifestAuditSummary,
    MaupDimension,
    SourceVerificationStage,
    VariableNature,
    audit_empirical_data_stage,
    validate_geographic_hierarchy_relations,
)

REQUIRED_DIRS = [
    ".github/workflows",
    "config",
    "data/raw",
    "data/intermediate",
    "data/processed",
    "data/synthetic",
    "src/water_risk/acquisition",
    "src/water_risk/ingestion",
    "src/water_risk/validation",
    "src/water_risk/geography",
    "src/water_risk/exposure",
    "src/water_risk/hazards",
    "src/water_risk/vulnerability",
    "src/water_risk/losses",
    "src/water_risk/dependence",
    "src/water_risk/aggregation",
    "src/water_risk/reporting",
    "tests/unit",
    "tests/integration",
    "tests/data_quality",
    "tests/reproducibility",
    "docs/methodology",
    "docs/data_dictionary",
    "scripts",
    "outputs",
]

REQUIRED_DOCS = [
    ".github/workflows/phase_gates.yml",
    "docs/methodology/architectural_spec_v2.md",
    "docs/methodology/v1_audit_triage_protocol.md",
    "docs/source_inventory.md",
    "docs/validation_protocol.md",
    "docs/data_dictionary/core_schema.md",
]

REQUIRED_DRIVERS = {
    "fluvial_flood",
    "pluvial_flood",
    "meteorological_drought",
    "hydrological_drought",
    "chronic_water_stress",
    "economic_exposure",
    "vulnerability",
    "economic_losses",
}

PHASE3_TO_5_PACKAGES = (
    "hazards",
    "exposure",
    "vulnerability",
    "losses",
    "dependence",
    "aggregation",
)

EXPECTED_GEO_HIERARCHY = ["region", "district", "basin", "subbasin"]
FORBIDDEN_AMBIGUOUS_PILOT_LABELS = ("ITB / Emilia-Romagna", "ITB/Emilia-Romagna")


def load_yaml(rel_path: str) -> dict:
    path = REPO_ROOT / rel_path
    if not path.is_file():
        raise FileNotFoundError(f"Missing required config file: {rel_path}")
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise TypeError(f"Config file must contain a YAML mapping: {rel_path}")
    return data


def check_phase0(
    *,
    require_raw_files: bool = False,
) -> tuple[list[str], list[ManifestAuditSummary]]:
    errors: list[str] = []
    audit_summaries: list[ManifestAuditSummary] = []

    for rel_dir in REQUIRED_DIRS:
        if not (REPO_ROOT / rel_dir).is_dir():
            errors.append(f"Missing required directory: {rel_dir}")

    for rel_doc in REQUIRED_DOCS:
        if not (REPO_ROOT / rel_doc).is_file():
            errors.append(f"Missing required Phase 0 file: {rel_doc}")

    sources_cfg = load_yaml("config/sources.yaml")
    geography_cfg = load_yaml("config/geography.yaml")
    model_cfg = load_yaml("config/model_config.yaml")

    # 1. Governance invariants and explicit separation of design vs scientific approval
    if model_cfg.get("scientific_data_or_model_approved") is not False:
        errors.append("scientific_data_or_model_approved must remain false before empirical validation")

    gov = model_cfg.get("governance", {})
    required_true_flags = (
        "strict_no_synthetic_in_empirical",
        "require_provenance_manifest",
        "require_raw_immutability",
        "require_driver_validation_before_aggregation",
        "require_empirical_dependence_check_before_copula",
        "enforce_epistemic_non_promotion",
    )
    for flag in required_true_flags:
        if gov.get(flag) is not True:
            errors.append(f"governance.{flag} must be true")
    if gov.get("allow_silent_fallback") is not False:
        errors.append("governance.allow_silent_fallback must be false")

    # 2. Epistemic 5-level taxonomy alignment between model_config.yaml and contracts.py
    expected_epistemic = [c.value for c in EpistemicClass]
    yaml_epistemic = model_cfg.get("epistemic_classes", [])
    if yaml_epistemic != expected_epistemic:
        errors.append(
            f"epistemic_classes mismatch: YAML={yaml_epistemic} vs contracts={expected_epistemic}"
        )

    # 3. Coverage thresholds and separate hydrometeo admissibility criteria load cleanly
    model_cfg_path = REPO_ROOT / "config" / "model_config.yaml"
    for section in ("national_publication", "pilot_validation"):
        try:
            CoverageThresholds.from_yaml_config(model_cfg_path, section=section)
        except (KeyError, TypeError, ValueError, OSError, yaml.YAMLError) as err:
            errors.append(f"Failed loading coverage_thresholds.{section}: {err}")
    for var_type in HydrometeoVariableType:
        try:
            HydrometeoAdmissibilityCriteria.from_yaml_config(model_cfg_path, var_type)
        except (KeyError, TypeError, ValueError, OSError, yaml.YAMLError) as err:
            errors.append(f"Failed loading hydrometeo_admissibility.{var_type.value}: {err}")

    # 4. Geography multi-scale: 4 levels, cardinality rules, 7 WISE districts vs historical ITD, Option 3 pilot
    hydro = geography_cfg.get("hydrographic", {})
    if hydro.get("hierarchy_levels") != EXPECTED_GEO_HIERARCHY:
        errors.append(
            f"hydrographic.hierarchy_levels must be {EXPECTED_GEO_HIERARCHY}, "
            f"got {hydro.get('hierarchy_levels')}"
        )
    expected_card = {
        "subbasin_to_basin": "many_to_one",
        "basin_to_district": "many_to_one",
        "region_to_district": "many_to_many",
    }
    if hydro.get("hierarchy_cardinality_rules") != expected_card:
        errors.append("hydrographic.hierarchy_cardinality_rules does not match required relational model")

    districts = hydro.get("districts", [])
    district_ids = {d.get("id") for d in districts if isinstance(d, dict)}
    if district_ids != set(OFFICIAL_ITALIAN_DISTRICT_IDS):
        errors.append(
            f"Hydrographic district IDs mismatch: found {sorted(district_ids)}, "
            f"expected official WISE set {sorted(OFFICIAL_ITALIAN_DISTRICT_IDS)}"
        )

    deprecated_ids = {
        d.get("id") for d in hydro.get("deprecated_historical_district_ids", []) if isinstance(d, dict)
    }
    if not HISTORICAL_DEPRECATED_DISTRICT_IDS.issubset(deprecated_ids):
        errors.append(
            "geography.yaml must explicitly document historical deprecated district IDs "
            f"{sorted(HISTORICAL_DEPRECATED_DISTRICT_IDS)}"
        )

    pilot = geography_cfg.get("pilot_area", {})
    if not pilot.get("enabled_first"):
        errors.append("pilot_area.enabled_first must be true in geography.yaml")
    if pilot.get("selected_option") != 3:
        errors.append(f"pilot_area.selected_option must be 3 (confirmed Option 3), got {pilot.get('selected_option')}")
    allowed_pilot_statuses = {
        "pending_data_feasibility",
        "confirmed_pilot_pair_itb_itc_pending_phase1_closure",
    }
    if pilot.get("subbasin_selection_status") not in allowed_pilot_statuses:
        errors.append(
            f"pilot_area.subbasin_selection_status invalid: {pilot.get('subbasin_selection_status')}"
        )
    if pilot.get("forbid_ambiguous_admin_hydro_labels") is not True:
        errors.append("pilot_area.forbid_ambiguous_admin_hydro_labels must be true in geography.yaml")

    candidates = pilot.get("candidate_subbasins", [])
    cand_districts = {c.get("district_id") for c in candidates if isinstance(c, dict)}
    if len(candidates) != 2 or len(cand_districts) != 2 or not cand_districts.issubset(OFFICIAL_ITALIAN_DISTRICT_IDS):
        errors.append("Option 3 pilot must declare 2 candidate subbasins in 2 distinct official districts")
    else:
        try:
            rels = [
                GeographicHierarchyRelation(
                    cod_reg="TBD",
                    district_id=c["district_id"],
                    basin_id=c["basin_id"],
                    subbasin_id=c["subbasin_id"],
                )
                for c in candidates
            ]
            validate_geographic_hierarchy_relations(rels)
        except (GovernanceViolationError, KeyError) as err:
            errors.append(f"Pilot candidate hierarchy relation invalid: {err}")

    core_schema_text = (REPO_ROOT / "docs/data_dictionary/core_schema.md").read_text(encoding="utf-8")
    spec_text = (REPO_ROOT / "docs/methodology/architectural_spec_v2.md").read_text(encoding="utf-8")
    val_text = (REPO_ROOT / "docs/validation_protocol.md").read_text(encoding="utf-8")
    geo_text = (REPO_ROOT / "config/geography.yaml").read_text(encoding="utf-8")
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    for did in sorted(OFFICIAL_ITALIAN_DISTRICT_IDS):
        if f'"{did}"' not in core_schema_text:
            errors.append(f"Official district '{did}' missing from docs/data_dictionary/core_schema.md")
        if f"`{did}`" not in spec_text:
            errors.append(f"Official district '{did}' missing from docs/methodology/architectural_spec_v2.md")

    for key in ("cod_reg", "district_id", "basin_id", "subbasin_id"):
        if f"`{key}`" not in core_schema_text:
            errors.append(f"Geographic hierarchy key `{key}` missing from docs/data_dictionary/core_schema.md")

    for label in FORBIDDEN_AMBIGUOUS_PILOT_LABELS:
        for fname, content in (
            ("config/geography.yaml", geo_text),
            ("docs/methodology/architectural_spec_v2.md", spec_text),
            ("docs/validation_protocol.md", val_text),
            ("docs/data_dictionary/core_schema.md", core_schema_text),
            ("README.md", readme_text),
        ):
            if label in content:
                errors.append(f"Ambiguous composite label '{label}' found in {fname}")

    cw = geography_cfg.get("crosswalk", {})
    if cw.get("forbid_centroid_only_join") is not True:
        errors.append("crosswalk.forbid_centroid_only_join must be true")
    if cw.get("forbid_silent_nearest_basin_fallback") is not True:
        errors.append("crosswalk.forbid_silent_nearest_basin_fallback must be true")
    if cw.get("require_physical_support_plausibility") is not True:
        errors.append("crosswalk.require_physical_support_plausibility must be true")
    if cw.get("require_maup_sensitivity_evaluation") is not True:
        errors.append("crosswalk.require_maup_sensitivity_evaluation must be true")
    expected_maup_dims = [d.value for d in MaupDimension]
    if cw.get("maup_required_dimensions") != expected_maup_dims:
        errors.append(
            f"crosswalk.maup_required_dimensions mismatch: {cw.get('maup_required_dimensions')} "
            f"vs {expected_maup_dims}"
        )

    allowed_bases = {b.value for b in CrosswalkWeightBasis}
    if set(cw.get("allowed_weight_bases", [])) != allowed_bases:
        errors.append("crosswalk.allowed_weight_bases in geography.yaml does not match CrosswalkWeightBasis")

    profiles = cw.get("variable_profiles", {})
    if not profiles:
        errors.append("crosswalk.variable_profiles must define variable-specific weighting rules")
    valid_natures = {n.value for n in VariableNature}
    required_profile_fields = (
        "variable_nature",
        "weight_basis",
        "support_layer",
        "zero_support_rule",
        "intra_cell_assumption",
        "maup_sensitivity_check",
    )
    for prof_name, prof_spec in profiles.items():
        for field_name in required_profile_fields:
            if not prof_spec.get(field_name):
                errors.append(f"Crosswalk profile '{prof_name}' missing required field '{field_name}'")
        if prof_spec.get("variable_nature") not in valid_natures:
            errors.append(f"Invalid variable_nature for crosswalk profile '{prof_name}'")
        if prof_spec.get("weight_basis") not in allowed_bases:
            errors.append(f"Invalid weight_basis for crosswalk profile '{prof_name}'")

    # 5. All 8 drivers registered, unvalidated, linked to valid epistemic & crosswalk profiles
    drivers = model_cfg.get("drivers", {})
    missing_drivers = REQUIRED_DRIVERS - set(drivers.keys())
    if missing_drivers:
        errors.append(f"Missing required drivers in model_config.yaml: {sorted(missing_drivers)}")
    for driver_id, spec in drivers.items():
        if spec.get("validation_status") != "UNVALIDATED":
            errors.append(
                f"Driver '{driver_id}' cannot be marked '{spec.get('validation_status')}' before Phase 3"
            )
        if spec.get("target_epistemic_class") not in expected_epistemic:
            errors.append(f"Driver '{driver_id}' has invalid target_epistemic_class")
        if spec.get("crosswalk_profile") not in profiles:
            errors.append(
                f"Driver '{driver_id}' references unknown crosswalk_profile '{spec.get('crosswalk_profile')}'"
            )

    # 6. Source inventory alignment with docs/source_inventory.md (19 core + 3 integrative = 22)
    inventory_doc = (REPO_ROOT / "docs/source_inventory.md").read_text(encoding="utf-8")
    sources = sources_cfg.get("sources", {})
    allowed_modes = set(sources_cfg.get("allowed_access_modes", []))
    allowed_probes = set(sources_cfg.get("allowed_probe_statuses", []))
    expected_stages = [s.value for s in SourceVerificationStage]
    if sources_cfg.get("allowed_verification_stages") != expected_stages:
        errors.append("sources.yaml allowed_verification_stages does not match SourceVerificationStage")

    if not sources:
        errors.append("config/sources.yaml contains no sources")
    for source_id, meta in sources.items():
        if f"`{source_id}`" not in inventory_doc:
            errors.append(
                f"Source '{source_id}' in config/sources.yaml is missing from docs/source_inventory.md"
            )
        if meta.get("access_mode") not in allowed_modes:
            errors.append(f"Source '{source_id}' has unlisted access_mode '{meta.get('access_mode')}'")
        if meta.get("epistemic_class") not in expected_epistemic:
            errors.append(f"Source '{source_id}' has invalid epistemic_class '{meta.get('epistemic_class')}'")
        probe_status = meta.get("endpoint_probe_status")
        if probe_status not in allowed_probes:
            errors.append(f"Source '{source_id}' has invalid endpoint_probe_status '{probe_status}'")
        ver_stage = meta.get("verification_stage")
        if ver_stage not in expected_stages:
            errors.append(f"Source '{source_id}' has invalid verification_stage '{ver_stage}'")
        # Consistency between verification_stage and dataset_verified
        if meta.get("dataset_verified") is True and ver_stage != SourceVerificationStage.VERIFIED.value:
            errors.append(
                f"Source '{source_id}' cannot have dataset_verified: true with verification_stage='{ver_stage}'"
            )
        if ver_stage in (
            SourceVerificationStage.CATALOGUED_ONLY.value,
            SourceVerificationStage.PORTAL_PROBED.value,
            SourceVerificationStage.DOWNLOADED.value,
            SourceVerificationStage.INSPECTED.value,
        ) and meta.get("dataset_verified") is True:
            errors.append(
                f"Source '{source_id}' prematurely marked dataset_verified before full verification"
            )

    # 7. Empirical data directories: distinguish full SHA-256 verification on disk vs metadata-only in CI
    known_source_ids = set(sources.keys())
    for stage in ("raw", "intermediate", "processed"):
        stage_dir = REPO_ROOT / "data" / stage
        if not stage_dir.is_dir():
            continue
        try:
            summary = audit_empirical_data_stage(
                stage_dir,
                known_sources=known_source_ids,
                stage=stage,
                require_raw_files=require_raw_files,
            )
            audit_summaries.append(summary)
        except (GovernanceViolationError, KeyError, TypeError, ValueError, OSError) as err:
            errors.append(f"Empirical data/manifest integrity violation in data/{stage}: {err}")

    # 8. Modeling boundary: no statistical models, simulations, or aggregations implemented yet
    for pkg in PHASE3_TO_5_PACKAGES:
        pkg_dir = REPO_ROOT / "src" / "water_risk" / pkg
        py_files = [p.name for p in pkg_dir.glob("*.py") if p.name != "__init__.py"]
        if py_files:
            errors.append(
                f"Phase boundary violation: modeling/aggregation code found in src/water_risk/{pkg}: {py_files}"
            )

    return errors, audit_summaries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Phase 0/1 architectural and manifest gates.")
    parser.add_argument(
        "--require-raw-files",
        action="store_true",
        help="Fail if any committed .manifest.json lacks its paired raw data file on disk.",
    )
    args = parser.parse_args(argv)

    errors, summaries = check_phase0(require_raw_files=args.require_raw_files)
    total_content = sum(s.content_verified_count for s in summaries)
    total_meta_only = sum(s.metadata_only_raw_absent_count for s in summaries)

    if errors:
        print("PHASE 0 GATE CHECK FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(
        "PHASE 0 GATE CHECK PASSED: structural, governance, geography, epistemic, and source checks green."
    )
    print(
        f"Empirical manifest audit: {total_content} content+SHA256 verified on disk; "
        f"{total_meta_only} metadata-only (raw file absent — dataset content NOT verified)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
