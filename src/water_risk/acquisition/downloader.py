"""Phase 1 reproducible acquisition utilities with mandatory SHA-256 provenance manifests."""

from __future__ import annotations

import ssl
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from water_risk.contracts import (
    DataOrigin,
    DatasetProvenance,
    EpistemicClass,
    GovernanceViolationError,
    MissingDataError,
    assert_empirical_path,
    compute_file_sha256,
    verify_dataset_bundle,
)

DEFAULT_USER_AGENT = "water-risk-quantitative-monitoring-v2/0.1 (empirical-research)"
DEFAULT_TIMEOUT_S = 60


def is_html_error_payload(payload_prefix: bytes) -> bool:
    """Detect HTML pages returned instead of expected binary/JSON/CSV/XML data."""
    snippet = payload_prefix[:512].lstrip().lower()
    return snippet.startswith((b"<!doctype html", b"<html")) or (
        snippet.startswith(b"<") and b"<html" in snippet
    )


def register_raw_file_with_manifest(
    *,
    data_path: Path,
    dataset_id: str,
    source_id: str,
    epistemic_class: EpistemicClass,
    url: str,
    reference_period: str,
    license_name: str,
    version: str,
    known_sources: Iterable[str],
    acquired_at_utc: str | None = None,
) -> tuple[Path, DatasetProvenance]:
    """Attach and verify an immutable SHA-256 provenance manifest for a raw empirical file."""
    assert_empirical_path(data_path)
    if source_id not in set(known_sources):
        raise GovernanceViolationError(
            f"Cannot register raw file with unknown source_id '{source_id}'."
        )
    sha256 = compute_file_sha256(data_path)
    timestamp = acquired_at_utc or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    provenance = DatasetProvenance(
        dataset_id=dataset_id,
        source_id=source_id,
        data_origin=DataOrigin.EMPIRICAL_OFFICIAL,
        epistemic_class=epistemic_class,
        url=url,
        acquired_at_utc=timestamp,
        reference_period=reference_period,
        license=license_name,
        sha256=sha256,
        version=version,
        transformations=(),
    )
    manifest_path = Path(f"{data_path}.manifest.json")
    manifest_path.write_text(provenance.to_json() + "\n", encoding="utf-8")
    verify_dataset_bundle(data_path, manifest_path, known_sources=known_sources, stage="raw")
    return manifest_path, provenance


def download_official_dataset(
    *,
    url: str,
    dest_path: Path,
    dataset_id: str,
    source_id: str,
    epistemic_class: EpistemicClass,
    reference_period: str,
    license_name: str,
    version: str,
    known_sources: Iterable[str],
    timeout_s: int = DEFAULT_TIMEOUT_S,
    allow_html: bool = False,
    extra_headers: Mapping[str, str] | None = None,
) -> tuple[Path, Path, DatasetProvenance]:
    """Download an official dataset atomically into data/raw/ and write its SHA-256 manifest.

    Never saves HTML error pages when binary/tabular/geospatial data is expected, and never
    applies a silent fallback on HTTP/network failure (raises MissingDataError).
    """
    assert_empirical_path(dest_path)
    if source_id not in set(known_sources):
        raise GovernanceViolationError(
            f"Refusing download for unregistered source_id '{source_id}'."
        )

    headers = {"User-Agent": DEFAULT_USER_AGENT}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout_s, context=ctx) as resp:
            if resp.status is not None and not (200 <= resp.status < 300):
                raise MissingDataError(f"HTTP {resp.status} while fetching {source_id} from {url}")
            payload = resp.read()
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as err:
        raise MissingDataError(
            f"Official source '{source_id}' unavailable at {url}: {type(err).__name__}: {err}"
        ) from err

    if not payload:
        raise MissingDataError(f"Empty response payload from '{source_id}' at {url}")
    if not allow_html and is_html_error_payload(payload):
        raise MissingDataError(
            f"Received HTML page instead of dataset payload from '{source_id}' at {url}"
        )

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    tmp_path.write_bytes(payload)
    tmp_path.replace(dest_path)

    manifest_path, provenance = register_raw_file_with_manifest(
        data_path=dest_path,
        dataset_id=dataset_id,
        source_id=source_id,
        epistemic_class=epistemic_class,
        url=url,
        reference_period=reference_period,
        license_name=license_name,
        version=version,
        known_sources=known_sources,
    )
    return dest_path, manifest_path, provenance
