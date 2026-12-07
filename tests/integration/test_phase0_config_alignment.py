"""Integration tests ensuring Phase 0 configs, docs, geography, epistemic taxonomy, and boundaries align."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml

from water_risk.contracts import (
    HISTORICAL_DEPRECATED_DISTRICT_IDS,
    OFFICIAL_ITALIAN_DISTRICT_IDS,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE_SCRIPT = REPO_ROOT / "scripts" / "check_phase0_gates.py"


def _load_gate_module():
    spec = importlib.util.spec_from_file_location("check_phase0_gates", GATE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_phase0_gates_script_passes_with_zero_errors() -> None:
    module = _load_gate_module()
    errors, summaries = module.check_phase0()
    assert errors == [], f"Phase 0 gate violations found: {errors}"
    assert any(s.stage == "raw" for s in summaries)


def test_official_wise_districts_and_no_legacy_v1_modules() -> None:
    geo = yaml.safe_load((REPO_ROOT / "config" / "geography.yaml").read_text(encoding="utf-8"))
    ids = {d["id"] for d in geo["hydrographic"]["districts"]}
    assert ids == set(OFFICIAL_ITALIAN_DISTRICT_IDS)
    assert "ITN" not in ids
    assert "ITD" not in ids

    deprecated = {d["id"] for d in geo["hydrographic"]["deprecated_historical_district_ids"]}
    assert set(HISTORICAL_DEPRECATED_DISTRICT_IDS).issubset(deprecated)
    assert geo["hydrographic"]["hierarchy_levels"] == ["region", "district", "basin", "subbasin"]
    assert geo["pilot_area"]["selected_option"] == 3
    assert (
        geo["pilot_area"]["subbasin_selection_status"]
        == "confirmed_pilot_pair_itb_itc_pending_phase1_closure"
    )
    cand_pairs = {(c["subbasin_name"], c["district_id"]) for c in geo["pilot_area"]["candidate_subbasins"]}
    assert cand_pairs == {
        ("Secchia", "ITB"),
        ("Ombrone Grossetano (Sasso d'Ombrone)", "ITC"),
    }
    suspended = geo["pilot_area"].get("suspended_candidates", [])
    assert any(
        s.get("subbasin_name") == "Sele"
        and s.get("district_id") == "ITF"
        and s.get("status") == "pending_institutional_data"
        for s in suspended
    )

    ci_workflow = REPO_ROOT / ".github" / "workflows" / "phase_gates.yml"
    assert ci_workflow.is_file()
    ci_cfg = yaml.safe_load(ci_workflow.read_text(encoding="utf-8"))
    assert "phase-gates" in ci_cfg["jobs"]

    # v2 must stay cleanly separated from v1 synthetic/MC modules during Phase 0
    forbidden_v1_modules = ("data.py", "benchmark.py", "montecarlo.py", "scoring.py", "glm_pricing.py")
    src_root = REPO_ROOT / "src" / "water_risk"
    for fname in forbidden_v1_modules:
        assert not (src_root / fname).exists(), f"Unexpected v1 module imported into v2: {fname}"


def test_no_source_declared_dataset_verified_before_phase1_feasibility() -> None:
    sources_cfg = yaml.safe_load((REPO_ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))
    sources = sources_cfg["sources"]
    core_19 = [sid for sid, m in sources.items() if m.get("source_group") == "core_19"]
    integrative_3 = [sid for sid, m in sources.items() if m.get("source_group") == "integrative_approved"]
    assert len(core_19) == 19
    assert len(integrative_3) == 3
    assert len(sources) == 22

    verified = [sid for sid, meta in sources.items() if meta.get("dataset_verified") is True]
    assert verified == [], f"Sources prematurely marked dataset_verified before Phase 1: {verified}"

    model_cfg = yaml.safe_load((REPO_ROOT / "config" / "model_config.yaml").read_text(encoding="utf-8"))
    assert model_cfg.get("phase_0_approved") is True
    assert model_cfg.get("phase_0_approval_scope") == "architecture_contracts_governance_tests_only"
    assert model_cfg.get("scientific_data_or_model_approved") is False
