"""Substantive integration tests reconciling the Phase 1 Technical Freeze doc against repo truth."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
FREEZE_DOC = REPO_ROOT / "docs" / "audits" / "PHASE1_TECHNICAL_FREEZE_2026-12-08.md"
SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
MODEL_CONFIG_YAML = REPO_ROOT / "config" / "model_config.yaml"
REGISTRY_YAML = REPO_ROOT / "config" / "transformation_registry.yaml"
DATA_DIR = REPO_ROOT / "data"

BASELINE_COMMIT_FULL = "8a26ee19550265508f0aac1cc9f17aeb46586d0a"


def _strip_code(cell: str) -> str:
    return cell.strip().strip("`").strip()


def _parse_section_table(markdown_text: str, section_prefix: str) -> list[list[str]]:
    """Extract data rows from the first Markdown table inside a numbered heading section."""
    lines = markdown_text.splitlines()
    in_section = False
    table_lines: list[str] = []
    seen_table = False

    for line in lines:
        if line.startswith("## "):
            if in_section:
                break
            if line.startswith(section_prefix):
                in_section = True
            continue
        if not in_section:
            continue
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            seen_table = True
            table_lines.append(stripped)
        elif seen_table:
            break

    assert len(table_lines) >= 3, f"Expected Markdown table in section {section_prefix!r}"
    # Skip header (index 0) and separator (index 1)
    rows: list[list[str]] = []
    for raw_row in table_lines[2:]:
        cells = [c.strip() for c in raw_row.strip("|").split("|")]
        rows.append(cells)
    return rows


def test_phase1_freeze_baseline_commit_and_governance_alignment() -> None:
    """Section 1 and Section 7 must match baseline commit 8a26ee1 and active governance flags."""
    assert FREEZE_DOC.is_file(), f"Missing Phase 1 Technical Freeze doc: {FREEZE_DOC}"
    text = FREEZE_DOC.read_text(encoding="utf-8")

    model_cfg = yaml.safe_load(MODEL_CONFIG_YAML.read_text(encoding="utf-8"))
    sources_cfg = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"]

    assert model_cfg["phase_0_approved"] is True
    assert model_cfg["scientific_data_or_model_approved"] is False
    verified_count = sum(1 for spec in sources_cfg.values() if spec.get("dataset_verified") is True)
    assert verified_count == 0

    # Baseline parent commit must be referenced with full 40-char SHA
    assert BASELINE_COMMIT_FULL in text
    assert f"dataset_verified: {verified_count}/{len(sources_cfg)}" in text
    assert "scientific_data_or_model_approved: false" in text

    # Section 7 must explicitly prohibit modeling, loss estimation, ASIA allocation, and promotion
    sec7_match = re.search(r"## 7\..*", text, flags=re.DOTALL)
    assert sec7_match is not None, "Missing Section 7 (explicit modeling prohibition)"
    sec7 = sec7_match.group(0)
    for token in ("AAL", "VaR", "TVaR", "ASIA", "dataset_verified: true"):
        assert token in sec7, f"Section 7 missing prohibition token {token!r}"


def test_phase1_freeze_reconciles_all_72_manifests_field_by_field() -> None:
    """Section 2 table must match all 72 frozen baseline manifests (which must remain unmutated on disk)."""
    text = FREEZE_DOC.read_text(encoding="utf-8")
    rows = _parse_section_table(text, "## 2.")

    disk_manifest_paths = sorted(DATA_DIR.rglob("*.manifest.json"))
    assert len(disk_manifest_paths) >= 72
    assert len(rows) == 72, f"Expected 72 frozen manifest rows in Section 2, got {len(rows)}"

    doc_by_path: dict[str, dict[str, object]] = {}
    for row in rows:
        assert len(row) == 8, f"Unexpected column count in Section 2 row: {row}"
        stage = _strip_code(row[1])
        rel_path = _strip_code(row[2])
        source_id = _strip_code(row[3])
        epistemic_class = _strip_code(row[4])
        version = _strip_code(row[5])
        size_bytes = int(row[6].replace(",", "").strip())
        sha_prefix = _strip_code(row[7]).rstrip(".")
        assert len(sha_prefix) == 16
        assert size_bytes > 0
        assert rel_path not in doc_by_path, f"Duplicate manifest entry in freeze doc: {rel_path}"
        doc_by_path[rel_path] = {
            "stage": stage,
            "source_id": source_id,
            "epistemic_class": epistemic_class,
            "version": version,
            "size_bytes": size_bytes,
            "sha_prefix": sha_prefix,
        }

    disk_by_path: dict[str, dict[str, object]] = {}
    for mpath in disk_manifest_paths:
        rel_path = str(mpath.relative_to(REPO_ROOT)).replace("\\", "/")
        payload = json.loads(mpath.read_text(encoding="utf-8"))
        expected_stage = "processed" if rel_path.startswith("data/processed/") else "raw"
        data_path = Path(str(mpath).removesuffix(".manifest.json"))
        expected_size: int | None = None
        if data_path.is_file():
            expected_size = data_path.stat().st_size
        elif "size_bytes" in payload:
            expected_size = int(payload["size_bytes"])
        disk_by_path[rel_path] = {
            "stage": expected_stage,
            "source_id": payload["source_id"],
            "epistemic_class": payload["epistemic_class"],
            "version": str(payload["version"]),
            "size_bytes": expected_size,
            "sha_prefix": str(payload["sha256"])[:16],
        }

    missing_frozen = set(doc_by_path) - set(disk_by_path)
    assert missing_frozen == set(), f"Frozen baseline manifests missing from disk: {missing_frozen}"
    for rel_path, actual in doc_by_path.items():
        expected = disk_by_path[rel_path]
        for key in ("stage", "source_id", "epistemic_class", "version", "sha_prefix"):
            assert actual[key] == expected[key], (
                f"Field {key!r} mismatch for {rel_path}: doc={actual[key]!r} vs disk={expected[key]!r}"
            )
        if expected["size_bytes"] is not None:
            assert actual["size_bytes"] == expected["size_bytes"], (
                f"Size mismatch for {rel_path}: doc={actual['size_bytes']} vs disk={expected['size_bytes']}"
            )


def test_phase1_freeze_reconciles_all_22_sources_and_4_transformations() -> None:
    """Section 4 must match all 22 sources and frozen 72-manifest counts; Section 5 matches 4 GPKGs."""
    text = FREEZE_DOC.read_text(encoding="utf-8")

    # Reconcile Section 4 against config/sources.yaml and the 72 frozen baseline manifests
    sources_cfg = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))["sources"]
    assert len(sources_cfg) == 22

    frozen_sec2_rows = _parse_section_table(text, "## 2.")
    frozen_paths = {_strip_code(r[2]) for r in frozen_sec2_rows}
    actual_counts: Counter[str] = Counter()
    for rel_m in frozen_paths:
        payload = json.loads((REPO_ROOT / rel_m).read_text(encoding="utf-8"))
        actual_counts[payload["source_id"]] += 1

    sec4_rows = _parse_section_table(text, "## 4.")
    assert len(sec4_rows) == 22, f"Expected 22 source rows in Section 4, got {len(sec4_rows)}"

    seen_sources: set[str] = set()
    total_doc_manifests = 0
    for row in sec4_rows:
        assert len(row) == 7, f"Unexpected column count in Section 4 row: {row}"
        sid = _strip_code(row[0])
        group = _strip_code(row[1])
        driver = _strip_code(row[2])
        mcount = int(row[3].strip())
        verified_str = _strip_code(row[5])

        assert sid in sources_cfg, f"Unknown source_id in Section 4: {sid}"
        assert sid not in seen_sources, f"Duplicate source_id in Section 4: {sid}"
        seen_sources.add(sid)

        spec = sources_cfg[sid]
        assert group == spec["source_group"], f"Group mismatch for {sid}"
        assert driver == spec["driver"], f"Driver mismatch for {sid}"
        assert mcount == actual_counts.get(sid, 0), (
            f"Manifest count mismatch for {sid}: doc={mcount} vs disk={actual_counts.get(sid, 0)}"
        )
        assert verified_str == ("true" if spec["dataset_verified"] else "false")
        total_doc_manifests += mcount

    assert seen_sources == set(sources_cfg)
    assert total_doc_manifests == 72

    # Reconcile Section 5 against config/transformation_registry.yaml
    registry = yaml.safe_load(REGISTRY_YAML.read_text(encoding="utf-8"))["transformations"]
    sec5_rows = _parse_section_table(text, "## 5.")
    assert len(sec5_rows) == len(registry) == 4

    doc_transforms: dict[str, tuple[str, str, int]] = {}
    for row in sec5_rows:
        assert len(row) == 6
        fname = _strip_code(row[0])
        gen_commit = _strip_code(row[2])
        sha_prefix = _strip_code(row[3]).rstrip(".")
        size_bytes = int(row[4].replace(",", "").strip())
        doc_transforms[fname] = (gen_commit, sha_prefix, size_bytes)

    expected_transforms: dict[str, tuple[str, str, int]] = {}
    for spec in registry.values():
        dp = spec["derived_product"]
        fname = Path(dp["derived_file"]).name
        gen_commit = str(
            spec["versioned_transformation"]["historical_generator"]["generating_commit_sha"]
        )[:7]
        expected_transforms[fname] = (gen_commit, str(dp["sha256"])[:16], int(dp["size_bytes"]))

    assert doc_transforms == expected_transforms
