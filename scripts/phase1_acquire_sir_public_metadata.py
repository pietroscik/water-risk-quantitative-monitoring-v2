"""Acquire official public SIR Toscana metadata documents for Gate 1.2 Linea B1 (Ombrone).

Downloads and verifies (size + cryptographic SHA-256) two public documents from www.sir.toscana.it
into data/raw/phase1_itc_ombrone/sir_metadata/ without modifying any pre-existing raw JSON files:
  1. idro_curve_TOS01005791.csv — active rating curve for Sasso d'Ombrone valid from 01/01/2025
     (documents ONLY its declared validity period; NEVER backdated to 2004-2024).
  2. criteri_di_validazione_e_cd.pdf — official SIR Toscana validation & rating-curve criteria.

Governance: acquisition of these public documents does NOT close STATION_METADATA_VALIDATED
(remains false) and does NOT promote any source to dataset_verified: true (remains 0/22).
"""

from __future__ import annotations

import json
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from water_risk.acquisition.downloader import download_official_dataset
from water_risk.contracts import (
    EpistemicClass,
    GovernanceViolationError,
    verify_dataset_bundle,
)

SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
SIR_META_DIR = REPO_ROOT / "data" / "raw" / "phase1_itc_ombrone" / "sir_metadata"


@dataclass(frozen=True)
class SirPublicDocumentSpec:
    """Official SIR Toscana public document specification."""

    filename: str
    url: str
    dataset_id: str
    source_id: str
    epistemic_class: EpistemicClass
    reference_period: str
    version: str
    license_name: str
    title: str
    governance_scope_note: str


PUBLIC_DOCS: tuple[SirPublicDocumentSpec, ...] = (
    SirPublicDocumentSpec(
        filename="idro_curve_TOS01005791.csv",
        url="https://www.sir.toscana.it/archivio/download.php?IDST=idro_curve&IDS=TOS01005791",
        dataset_id="sir_toscana_idro_curve_TOS01005791_csv",
        source_id="HAZ_HYDRO_ARPA_ISPRA",
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        reference_period="valid_from_2025-01-01_only",
        version="SIR_Toscana_active_curve_2025-01-01",
        license_name="CC-BY-4.0_Regione_Toscana_SIR",
        title="SIR Toscana — Scala di deflusso attiva TOS01005791 Sasso d'Ombrone (valida dal 01/01/2025)",
        governance_scope_note=(
            "Documents ONLY the declared validity period starting 2025-01-01. "
            "MUST NOT be backdated to 2004-2024; historical pre-2025 rating curves and "
            "direct discharge measurements remain pending formal SIR Toscana request."
        ),
    ),
    SirPublicDocumentSpec(
        filename="criteri_di_validazione_e_cd.pdf",
        url="https://www.sir.toscana.it/supports/download/criteri_di_validazione_e_cd.pdf",
        dataset_id="sir_toscana_criteri_di_validazione_e_cd_pdf",
        source_id="HAZ_HYDRO_ARPA_ISPRA",
        epistemic_class=EpistemicClass.OFFICIAL_DERIVED_PRODUCT,
        reference_period="official_methodology_document",
        version="SIR_Toscana_criteri_validazione_public_pdf",
        license_name="CC-BY-4.0_Regione_Toscana_SIR",
        title="SIR Toscana — Criteri di validazione dei dati idrometeorologici e scale di deflusso",
        governance_scope_note=(
            "Documents general SIR Toscana pre-validation and validation workflow. "
            "Does NOT define undocumented flag 'A' and does NOT replace station-level "
            "relocation, sensor, or rating-curve history."
        ),
    ),
)


def _load_known_sources() -> set[str]:
    return set(yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"].keys())


def _probe_http_headers(url: str) -> dict[str, str | None]:
    req = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": "water-risk-quantitative-monitoring-v2/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return {
                "http_last_modified": resp.headers.get("Last-Modified"),
                "http_etag": resp.headers.get("ETag"),
                "http_content_type": resp.headers.get("Content-Type"),
            }
    except OSError:
        return {
            "http_last_modified": None,
            "http_etag": None,
            "http_content_type": None,
        }


def acquire_all() -> None:
    known_sources = _load_known_sources()
    SIR_META_DIR.mkdir(parents=True, exist_ok=True)

    for spec in PUBLIC_DOCS:
        dest = SIR_META_DIR / spec.filename
        manifest_p = Path(f"{dest}.manifest.json")
        if dest.is_file() and manifest_p.is_file():
            prov = verify_dataset_bundle(dest, manifest_p, known_sources=known_sources, stage="raw")
            print(f"[SKIP verified] {dest.name}: {dest.stat().st_size:,} B | sha256={prov.sha256[:16]}...")
            continue

        http_meta = _probe_http_headers(spec.url)
        out_p, manifest_p, prov = download_official_dataset(
            url=spec.url,
            dest_path=dest,
            dataset_id=spec.dataset_id,
            source_id=spec.source_id,
            epistemic_class=spec.epistemic_class,
            reference_period=spec.reference_period,
            license_name=spec.license_name,
            version=spec.version,
            known_sources=known_sources,
            timeout_s=60,
        )

        actual_size = out_p.stat().st_size
        if actual_size <= 0:
            raise GovernanceViolationError(f"Downloaded file is empty: {out_p}")
        verified_prov = verify_dataset_bundle(out_p, manifest_p, known_sources=known_sources, stage="raw")

        manifest_data = json.loads(manifest_p.read_text(encoding="utf-8"))
        manifest_data["title"] = spec.title
        manifest_data["original_filename"] = spec.filename
        manifest_data["source_host"] = urlparse(spec.url).hostname
        manifest_data["size_bytes"] = actual_size
        manifest_data["local_rel_path"] = str(out_p.relative_to(REPO_ROOT)).replace("\\", "/")
        manifest_data["http_last_modified"] = http_meta["http_last_modified"]
        manifest_data["http_etag"] = http_meta["http_etag"]
        manifest_data["http_content_type"] = http_meta["http_content_type"]
        manifest_data["post_download_verification"] = "size_and_sha256_reverified_on_disk"
        manifest_data["governance_scope_note"] = spec.governance_scope_note
        manifest_data["transformations"] = []
        manifest_p.write_text(json.dumps(manifest_data, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        # Re-verify bundle immutability after enriching metadata fields
        verify_dataset_bundle(out_p, manifest_p, known_sources=known_sources, stage="raw")
        print(f"[OK verified] {out_p.name}: {actual_size:,} B | sha256={verified_prov.sha256}")


if __name__ == "__main__":
    acquire_all()
