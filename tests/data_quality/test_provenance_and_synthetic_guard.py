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
    ManifestVerificationStatus,
    MissingDataError,
    MissingReasonCode,
    SyntheticDataInEmpiricalPipelineError,
    assert_empirical_path,
    audit_empirical_data_stage,
    compute_file_sha256,
    inspect_missing_values,
    verify_dataset_bundle,
    verify_manifest_metadata,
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


def test_manifest_audit_distinguishes_local_content_verification_from_ci_metadata_only(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "data" / "raw" / "sub"
    raw_dir.mkdir(parents=True)

    # File 1: raw data present on disk alongside valid manifest -> CONTENT_AND_SHA256_VERIFIED
    present_file = raw_dir / "present.json"
    present_file.write_text('{"ok": true}\n', encoding="utf-8")
    present_sha = compute_file_sha256(present_file)
    prov_present = DatasetProvenance(
        dataset_id="present_ds",
        source_id="GEO_ISTAT_BOUNDARIES",
        data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
        epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
        url="https://www.istat.it/",
        acquired_at_utc="2026-12-07T16:00:00Z",
        reference_period="2025",
        license="CC-BY-4.0",
        sha256=present_sha,
        version="2025",
    )
    Path(f"{present_file}.manifest.json").write_text(prov_present.to_json(), encoding="utf-8")

    # File 2: CI scenario — manifest committed, paired raw binary absent on disk
    absent_manifest = raw_dir / "absent_in_ci.zip.manifest.json"
    prov_absent = DatasetProvenance(
        dataset_id="absent_ds",
        source_id="HAZ_HYDRO_ARPA_ISPRA",
        data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
        epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
        url="https://www.sir.toscana.it/",
        acquired_at_utc="2026-12-07T16:00:00Z",
        reference_period="2004-2025",
        license="CC-BY-4.0",
        sha256="a" * 64,
        version="2026-12-07",
    )
    absent_manifest.write_text(prov_absent.to_json(), encoding="utf-8")

    # CI/default mode: validates both, NEVER counts absent raw file as content-verified
    summary = audit_empirical_data_stage(
        tmp_path / "data" / "raw",
        known_sources=KNOWN_SOURCES,
        stage="raw",
        require_raw_files=False,
    )
    assert summary.content_verified_count == 1
    assert summary.metadata_only_raw_absent_count == 1
    by_id = {e.dataset_id: e.status for e in summary.entries}
    assert by_id["present_ds"] is ManifestVerificationStatus.CONTENT_AND_SHA256_VERIFIED
    assert by_id["absent_ds"] is ManifestVerificationStatus.METADATA_ONLY_RAW_ABSENT

    # Strict local mode (`require_raw_files=True`): absent raw file MUST fail
    with pytest.raises(MissingDataError):
        audit_empirical_data_stage(
            tmp_path / "data" / "raw",
            known_sources=KNOWN_SOURCES,
            stage="raw",
            require_raw_files=True,
        )

    # Corrupted/synthetic manifest MUST fail even when raw file is absent (CI metadata check)
    bad_manifest = raw_dir / "bad_synthetic.csv.manifest.json"
    bad_prov = DatasetProvenance(
        dataset_id="bad_syn",
        source_id="HAZ_HYDRO_ARPA_ISPRA",
        data_origin=DataOrigin.SYNTHETIC_TEST_FIXTURE,
        epistemic_class=EpistemicClass.SIMULATION_OR_SCENARIO,
        url="https://example.org/",
        acquired_at_utc="2026-12-07T16:00:00Z",
        reference_period="2025",
        license="internal",
        sha256="b" * 64,
        version="1.0",
    )
    bad_manifest.write_text(bad_prov.to_json(), encoding="utf-8")
    with pytest.raises(SyntheticDataInEmpiricalPipelineError):
        verify_manifest_metadata(bad_manifest, known_sources=KNOWN_SOURCES, stage="raw")
    with pytest.raises(SyntheticDataInEmpiricalPipelineError):
        audit_empirical_data_stage(
            tmp_path / "data" / "raw",
            known_sources=KNOWN_SOURCES,
            stage="raw",
            require_raw_files=False,
        )
