"""Reproducibility tests verifying deterministic hashing, manifest serialization, and gate execution."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from water_risk.contracts import (
    DataOrigin,
    DatasetProvenance,
    EpistemicClass,
    compute_file_sha256,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_FIXTURE = REPO_ROOT / "data" / "synthetic" / "sample_fixture.csv"
GATE_SCRIPT = REPO_ROOT / "scripts" / "check_phase0_gates.py"


def test_sha256_and_manifest_roundtrip_are_deterministic() -> None:
    digest_1 = compute_file_sha256(SYNTHETIC_FIXTURE)
    digest_2 = compute_file_sha256(SYNTHETIC_FIXTURE)
    assert digest_1 == digest_2

    prov = DatasetProvenance(
        dataset_id="repro_fixture",
        source_id="SYNTHETIC_ONLY",
        data_origin=DataOrigin.SYNTHETIC_TEST_FIXTURE,
        epistemic_class=EpistemicClass.SIMULATION_OR_SCENARIO,
        url="local://repro",
        acquired_at_utc="2026-12-07T00:00:00Z",
        reference_period="2026",
        license="internal-test",
        sha256=digest_1,
        version="1.0.0",
        transformations=("normalize_pro_com", "validate_schema"),
    )
    serialized_1 = prov.to_json()
    restored = DatasetProvenance.from_json(serialized_1)
    serialized_2 = restored.to_json()

    assert restored == prov
    assert serialized_1 == serialized_2


def test_phase0_gate_check_is_deterministic_across_repeated_runs() -> None:
    spec = importlib.util.spec_from_file_location("check_phase0_gates", GATE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    errors_1, summaries_1 = module.check_phase0()
    errors_2, summaries_2 = module.check_phase0()
    assert errors_1 == errors_2 == []
    assert summaries_1 == summaries_2
