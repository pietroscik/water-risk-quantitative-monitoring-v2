"""Unit tests for Phase 1 reproducible acquisition downloader and manifest registration."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from water_risk.acquisition.downloader import (
    download_official_dataset,
    is_html_error_payload,
    register_raw_file_with_manifest,
)
from water_risk.contracts import (
    EpistemicClass,
    GovernanceViolationError,
    MissingDataError,
    SyntheticDataInEmpiricalPipelineError,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
KNOWN_SOURCES = set(
    yaml.safe_load((REPO_ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))[
        "sources"
    ].keys()
)


def test_html_error_payload_detection() -> None:
    assert is_html_error_payload(b"<!DOCTYPE html><html><body>503 Error</body></html>")
    assert is_html_error_payload(b"   <html><head><title>Not Found</title></head></html>")
    assert not is_html_error_payload(b'{"type": "FeatureCollection", "features": []}')
    assert not is_html_error_payload(b"PK\x03\x04zipheader")


def test_register_raw_file_writes_verified_manifest_and_blocks_synthetic(tmp_path: Path) -> None:
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    raw_file = raw_dir / "sample_official.csv"
    raw_file.write_text("pro_com,name\n037006,Bologna\n", encoding="utf-8")

    manifest_path, prov = register_raw_file_with_manifest(
        data_path=raw_file,
        dataset_id="istat_test_sample",
        source_id="GEO_ISTAT_BOUNDARIES",
        epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
        url="https://www.istat.it/example.zip",
        reference_period="2025",
        license_name="CC-BY-4.0",
        version="2025.1",
        known_sources=KNOWN_SOURCES,
    )
    assert manifest_path.is_file()
    assert prov.transformations == ()
    assert len(prov.sha256) == 64

    # Unknown source_id must fail
    with pytest.raises(GovernanceViolationError):
        register_raw_file_with_manifest(
            data_path=raw_file,
            dataset_id="bad_source",
            source_id="NON_EXISTENT_SOURCE",
            epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
            url="https://example.org/data.csv",
            reference_period="2025",
            license_name="CC-BY-4.0",
            version="1.0",
            known_sources=KNOWN_SOURCES,
        )

    # Synthetic destination path must be rejected
    syn_dir = tmp_path / "data" / "synthetic"
    syn_dir.mkdir(parents=True)
    syn_file = syn_dir / "fake.csv"
    syn_file.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(SyntheticDataInEmpiricalPipelineError):
        register_raw_file_with_manifest(
            data_path=syn_file,
            dataset_id="forbidden_syn",
            source_id="GEO_ISTAT_BOUNDARIES",
            epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
            url="https://example.org/data.csv",
            reference_period="2025",
            license_name="CC-BY-4.0",
            version="1.0",
            known_sources=KNOWN_SOURCES,
        )


def test_download_official_dataset_rejects_html_and_supports_atomic_manifest(tmp_path: Path) -> None:
    src_data = tmp_path / "upstream_valid.csv"
    src_data.write_text("station_id,precip_mm\nST01,12.4\n", encoding="utf-8")
    dest_file = tmp_path / "data" / "raw" / "precip_valid.csv"

    saved_path, manifest_path, prov = download_official_dataset(
        url=src_data.as_uri(),
        dest_path=dest_file,
        dataset_id="precip_station_test",
        source_id="HAZ_METEO_SCIA_ARPA",
        epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
        reference_period="2000-2025",
        license_name="CC-BY-4.0",
        version="1.0",
        known_sources=KNOWN_SOURCES,
    )
    assert saved_path == dest_file
    assert manifest_path.is_file()
    assert prov.source_id == "HAZ_METEO_SCIA_ARPA"

    # HTML error response must raise MissingDataError and never write dest file
    html_err = tmp_path / "upstream_error.html"
    html_err.write_text("<!DOCTYPE html><html><body>Maintenance</body></html>", encoding="utf-8")
    bad_dest = tmp_path / "data" / "raw" / "should_not_exist.csv"
    with pytest.raises(MissingDataError):
        download_official_dataset(
            url=html_err.as_uri(),
            dest_path=bad_dest,
            dataset_id="bad_html",
            source_id="HAZ_METEO_SCIA_ARPA",
            epistemic_class=EpistemicClass.DIRECT_OBSERVATION,
            reference_period="2000-2025",
            license_name="CC-BY-4.0",
            version="1.0",
            known_sources=KNOWN_SOURCES,
        )
    assert not bad_dest.exists()
