"""Concrete stress tests for provenance, raw immutability, synthetic blocking, and missing-data rules."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
import yaml

from water_risk.contracts import (
    DataOrigin,
    DatasetProvenance,
    EpistemicClass,
    ExplicitMissingState,
    GovernanceViolationError,
    MissingDataError,
    MissingReasonCode,
    SyntheticDataInEmpiricalPipelineError,
    assert_empirical_path,
    compute_file_sha256,
    inspect_missing_values,
    verify_dataset_bundle,
    verify_unchanged_during_execution,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_FIXTURE = REPO_ROOT / "data" / "synthetic" / "sample_fixture.csv"
KNOWN_SOURCES = set(
    yaml.safe_load((REPO_ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))["sources"].keys()
)


def test_synthetic_paths_blocked_including_relative_traversal_and_case() -> None:
    with pytest.raises(SyntheticDataInEmpiricalPipelineError):
        assert_empirical_path(SYNTHETIC_FIXTURE)
    with pytest.raises(SyntheticDataInEmpiricalPipelineError):
        assert_empirical_path(Path("data/synthetic/sample_fixture.csv"))
    with pytest.raises(SyntheticDataInEmpiricalPipelineError):
        assert_empirical_path(REPO_ROOT / "data" / "raw" / ".." / "synthetic" / "sample_fixture.csv")
    with pytest.raises(SyntheticDataInEmpiricalPipelineError):
        assert_empirical_path(Path("C:/tmp/DATA/SYNTHETIC/fake.csv"))


def test_synthetic_origin_rejected_even_when_file_is_placed_in_raw(tmp_path: Path) -> None:
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    sneaky_file = raw_dir / "disguised.csv"
    sneaky_file.write_text("pro_com,val\n037006,10\n", encoding="utf-8")
    digest = compute_file_sha256(sneaky_file)

    prov = DatasetProvenance(
        dataset_id="disguised_synthetic",
        source_id="HAZ_FLUVIAL_IDROGEO",
        data_origin=DataOrigin.SYNTHETIC_TEST_FIXTURE,
        epistemic_class=EpistemicClass.SIMULATION_OR_SCENARIO,
        url="https://idrogeo.isprambiente.it/",
        acquired_at_utc="2026-12-07T16:00:00Z",
        reference_period="2024",
        license="CC-BY-SA-4.0",
        sha256=digest,
        version="1.0",
    )
    manifest_path = Path(f"{sneaky_file}.manifest.json")
    manifest_path.write_text(prov.to_json(), encoding="utf-8")

    with pytest.raises(SyntheticDataInEmpiricalPipelineError):
        verify_dataset_bundle(sneaky_file, known_sources=KNOWN_SOURCES, stage="raw")


def test_unmanifested_unknown_source_and_mutated_raw_all_fail(tmp_path: Path) -> None:
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    data_file = raw_dir / "idrogeo_sample.csv"
    data_file.write_text("pro_com,p3_area_m2\n037006,1000\n", encoding="utf-8")

    # 1. Missing manifest must fail explicitly
    with pytest.raises(MissingDataError):
        verify_dataset_bundle(data_file, known_sources=KNOWN_SOURCES, stage="raw")

    sha = compute_file_sha256(data_file)

    # 2. Unknown source_id must fail
    unknown_prov = DatasetProvenance(
        dataset_id="idrogeo_unknown",
        source_id="UNREGISTERED_SOURCE_XYZ",
        data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        url="https://example.org/",
        acquired_at_utc="2026-12-07T16:00:00Z",
        reference_period="2024",
        license="CC-BY-4.0",
        sha256=sha,
        version="2024.1",
    )
    manifest_path = Path(f"{data_file}.manifest.json")
    manifest_path.write_text(unknown_prov.to_json(), encoding="utf-8")
    with pytest.raises(GovernanceViolationError):
        verify_dataset_bundle(data_file, known_sources=KNOWN_SOURCES, stage="raw")

    # 3. Raw dataset with non-empty transformations must fail (immutability of raw)
    transformed_raw = DatasetProvenance(
        dataset_id="idrogeo_bad_raw",
        source_id="HAZ_FLUVIAL_IDROGEO",
        data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        url="https://idrogeo.isprambiente.it/",
        acquired_at_utc="2026-12-07T16:00:00Z",
        reference_period="2024",
        license="CC-BY-SA-4.0",
        sha256=sha,
        version="2024.1",
        transformations=("fillna_zero",),
    )
    manifest_path.write_text(transformed_raw.to_json(), encoding="utf-8")
    with pytest.raises(GovernanceViolationError):
        verify_dataset_bundle(data_file, known_sources=KNOWN_SOURCES, stage="raw")

    # 4. Valid raw bundle passes, then mid-run file mutation is caught
    valid_prov = DatasetProvenance(
        dataset_id="idrogeo_valid",
        source_id="HAZ_FLUVIAL_IDROGEO",
        data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        url="https://idrogeo.isprambiente.it/",
        acquired_at_utc="2026-12-07T16:00:00+00:00",
        reference_period="2024",
        license="CC-BY-SA-4.0",
        sha256=sha,
        version="2024.1",
    )
    manifest_path.write_text(valid_prov.to_json(), encoding="utf-8")
    verify_dataset_bundle(data_file, known_sources=KNOWN_SOURCES, stage="raw")
    verify_unchanged_during_execution(data_file, sha)

    # Mutate file silently -> both bundle and execution-invariance checks must fail
    data_file.write_text("pro_com,p3_area_m2\n037006,9999\n", encoding="utf-8")
    with pytest.raises(GovernanceViolationError):
        verify_dataset_bundle(data_file, known_sources=KNOWN_SOURCES, stage="raw")
    with pytest.raises(GovernanceViolationError):
        verify_unchanged_during_execution(data_file, sha)


def test_provenance_rejects_invalid_utc_timestamps() -> None:
    digest = compute_file_sha256(SYNTHETIC_FIXTURE)
    for bad_ts in ("2026-12-07 16:00:00", "2026-12-07T16:00:00+02:00", "not-a-timestamp"):
        with pytest.raises(GovernanceViolationError):
            DatasetProvenance(
                dataset_id="bad_ts",
                source_id="HAZ_FLUVIAL_IDROGEO",
                data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
                epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
                url="https://idrogeo.isprambiente.it/",
                acquired_at_utc=bad_ts,
                reference_period="2024",
                license="CC-BY-SA-4.0",
                sha256=digest,
                version="1.0",
            )


def test_missing_and_sentinel_values_never_coerced_silently() -> None:
    units = ["037006", "037007", "037008", "037009", "037010"]
    # Contains ISPRA sentinel (-1), Aqueduct sentinel (-9999), NaN, and None
    dirty_values = [12.5, -1, -9999.0, math.nan, None]

    # Strict mode raises MissingDataError
    with pytest.raises(MissingDataError):
        inspect_missing_values(dirty_values, units, source_id="HAZ_FLUVIAL_IDROGEO")

    # Explicit-state mode returns structured ExplicitMissingState without coercing to 0.0
    state = inspect_missing_values(
        dirty_values, units, source_id="HAZ_FLUVIAL_IDROGEO", allow_explicit_state=True
    )
    assert isinstance(state, ExplicitMissingState)
    assert state.reason_code is MissingReasonCode.SENTINEL_MISSING
    assert state.affected_units == ("037007", "037008", "037009", "037010")

    # Clean data returns None
    assert inspect_missing_values([12.5, 0.0, 3.1], units[:3], source_id="HAZ_FLUVIAL_IDROGEO") is None

    # ExplicitMissingState cannot be created with empty affected_units
    with pytest.raises(GovernanceViolationError):
        ExplicitMissingState(
            source_id="HAZ_FLUVIAL_IDROGEO",
            reason_code=MissingReasonCode.SPATIAL_GAP,
            affected_units=(),
            detail="Invalid empty affected_units",
        )
