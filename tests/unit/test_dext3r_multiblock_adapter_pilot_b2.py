"""Tests for real 4-block ARPAE Dext3r parser, semantic validator, negative cases, and B2 pilot regression.

Note on CI vs local empirical verification:
- Remote CI (where raw `.zip`/`.csv` binaries are gitignored) executes all manifest cross-checks,
  controlled 4-block normalization tests, unforgeable SHA-256/ZIP provenance tests, Pettitt
  incomplete-year exclusion tests, and negative contract tests.
- Local empirical regression (`test_real_b2_pilot_trio_reproduces_independent_audit_and_baiso_overlap`)
  runs whenever the 3 immutable raw Dext3r CSVs and 3 parent ZIPs are present on disk and is skipped
  otherwise.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from water_risk.acquisition.arpae_dext3r_adapter import (
    Dext3rAnomalyScreeningStatus,
    Dext3rContractError,
    Dext3rCoverageVerdict,
    Dext3rMalformedFileError,
    Dext3rMetrologicalValidationStatus,
    Dext3rUnsupportedFormatError,
    Dext3rVariableKind,
    VerifiedDext3rProvenance,
    audit_dext3r_csv_file,
    audit_dext3r_multiblock_csv_file,
    parse_dext3r_multiblock_text,
    validate_and_audit_dext3r_multiblock_csv,
    verify_csv_against_manifest,
)
from water_risk.validation.dataset_status import (
    DataAcquisitionStatus,
    DataQualityStatus,
    ModelApprovalStatus,
    ScientificUseStatus,
)
from water_risk.validation.hydrometeo_diagnostics import compare_network_overlap

REPO_ROOT = Path(__file__).resolve().parents[2]
DEXT3R_RAW_DIR = REPO_ROOT / "data" / "raw" / "phase1_hydrometeo" / "secchia_itb" / "dext3r"

LUGO_CSV = DEXT3R_RAW_DIR / "dexter-929882f2-1658-469f-8bda-3efd401e7fe6.csv"
LUGO_MANIFEST = DEXT3R_RAW_DIR / "dexter-929882f2-1658-469f-8bda-3efd401e7fe6.csv.manifest.json"
LUGO_ZIP = DEXT3R_RAW_DIR / "dexter-929882f2-1658-469f-8bda-3efd401e7fe6.zip"
LUGO_ZIP_MANIFEST = DEXT3R_RAW_DIR / "dexter-929882f2-1658-469f-8bda-3efd401e7fe6.zip.manifest.json"

BAISO_SIMNPR_CSV = DEXT3R_RAW_DIR / "dexter-120685a8-7683-4cae-8c8a-23a5748b7580.csv"
BAISO_SIMNPR_MANIFEST = (
    DEXT3R_RAW_DIR / "dexter-120685a8-7683-4cae-8c8a-23a5748b7580.csv.manifest.json"
)
BAISO_SIMNPR_ZIP = DEXT3R_RAW_DIR / "dexter-120685a8-7683-4cae-8c8a-23a5748b7580.zip"
BAISO_SIMNPR_ZIP_MANIFEST = (
    DEXT3R_RAW_DIR / "dexter-120685a8-7683-4cae-8c8a-23a5748b7580.zip.manifest.json"
)

BAISO_IDROST_CSV = DEXT3R_RAW_DIR / "dexter-0ecff2ac-745f-4164-a867-38251595a54f.csv"
BAISO_IDROST_MANIFEST = (
    DEXT3R_RAW_DIR / "dexter-0ecff2ac-745f-4164-a867-38251595a54f.csv.manifest.json"
)
BAISO_IDROST_ZIP = DEXT3R_RAW_DIR / "dexter-0ecff2ac-745f-4164-a867-38251595a54f.zip"
BAISO_IDROST_ZIP_MANIFEST = (
    DEXT3R_RAW_DIR / "dexter-0ecff2ac-745f-4164-a867-38251595a54f.zip.manifest.json"
)

EXPECTED_PILOT_PAIRS = (
    {
        "request_id": "929882f2-1658-469f-8bda-3efd401e7fe6",
        "station_id": "-/1065365,4443329/idrtl9",
        "station_name": "Lugo",
        "network": "idrtl9",
        "variable_id": "0,0,86400/1,-,-,-/B13226",
        "unit": "M**3/S",
        "window": "2004-01-01..2025-12-31",
        "zip_sha256": "1ef5d2400f0a1ac48749686d64f97feb2643a9a99575f4b8eaf44ab8b863ff8e",
        "zip_size": 64720,
        "csv_sha256": "b06c8d8aefa393d5a3c1067cafb64336b3180a3c0c3c4e5a54eb61abcc5c1b7f",
        "csv_size": 468949,
    },
    {
        "request_id": "120685a8-7683-4cae-8c8a-23a5748b7580",
        "station_id": "-/1060571,4449907/simnpr",
        "station_name": "Baiso",
        "network": "simnpr",
        "variable_id": "1,0,86400/1,-,-,-/B13011",
        "unit": "KG/M**2",
        "window": "2004-01-01..2025-12-31",
        "zip_sha256": "c2636b7bdea482caa92623d0f71a3c4cd5c7e0d555b75bd5d0cc545df6671238",
        "zip_size": 46577,
        "csv_sha256": "fbda079cd0f849e539ea6236f18578f0fbf6d4ef1b15cfcecf96dcfeabfeab23",
        "csv_size": 459171,
    },
    {
        "request_id": "0ecff2ac-745f-4164-a867-38251595a54f",
        "station_id": "-/1060570,4449907/idrost",
        "station_name": "Baiso",
        "network": "idrost",
        "variable_id": "1,0,86400/1,-,-,-/B13011",
        "unit": "KG/M**2",
        "window": "2004-01-01..2023-12-31",
        "zip_sha256": "b15bc02321d40588fe4c694faa17d7b3c0f01b5a3e2d5e1b58bbc5797a6a2e28",
        "zip_size": 34459,
        "csv_sha256": "b7544ee6b0343e91da68b886f571225b801a1b8c7641151e75884932ba4f7189",
        "csv_size": 396467,
    },
)


def _build_lugo_4block_csv(
    *,
    provider: str = "Arpae-SIMC",
    preamble_station: str = "Lugo",
    time_header: str = "Inizio validità (UTC),Fine validità (UTC)",
    value_header: str = "Portata media giornaliera (M**3/S)",
    extra_header_cols: str = "",
    rows: list[str] | None = None,
    station_rows: list[str] | None = None,
    var_rows: list[str] | None = None,
    include_station_block: bool = True,
    include_var_block: bool = True,
    station_header: str = (
        "Nome della stazione,Rete di misura,Comune,Provincia,Regione,Nazione,"
        "Altezza (Metri sul livello del mare),Longitudine (Gradi Centesimali),"
        "Latitudine (Gradi Centesimali),Bacino"
    ),
    var_header: str = "Nome della variabile,Unita' di misura",
) -> str:
    data_rows = (
        rows
        if rows is not None
        else [
            "2003-12-31 00:00:00+00:00,2004-01-01 00:00:00+00:00,48.62",
            "2004-01-01 00:00:00+00:00,2004-01-02 00:00:00+00:00, 0.0 ",
            "2004-01-02 00:00:00+00:00,2004-01-03 00:00:00+00:00,   ",
            "2004-01-03 00:00:00+00:00,2004-01-04 00:00:00+00:00,  18.07 ",
        ]
    )
    st_rows = (
        station_rows
        if station_rows is not None
        else ["Lugo,idrtl9,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,247.0,10.653654,44.43329,SECCHIA"]
    )
    v_rows = var_rows if var_rows is not None else ["Portata media giornaliera,M**3/S"]
    hdr = f"{time_header},{value_header}"
    if extra_header_cols:
        hdr = f"{hdr},{extra_header_cols}"
    parts = [provider, "", preamble_station, hdr, *data_rows]
    if include_station_block:
        parts.extend(["", "", "", station_header, *st_rows])
    if include_var_block:
        parts.extend(["", "", var_header, *v_rows])
    return "\r\n".join(parts) + "\r\n"


def test_b2_pilot_manifests_cross_consistency_and_optional_disk_check() -> None:
    """Verify cross-consistency of all 6 committed ZIP/CSV manifests (and on-disk binaries when present)."""
    for pair in EXPECTED_PILOT_PAIRS:
        req = pair["request_id"]
        zip_mpath = DEXT3R_RAW_DIR / f"dexter-{req}.zip.manifest.json"
        csv_mpath = DEXT3R_RAW_DIR / f"dexter-{req}.csv.manifest.json"
        assert zip_mpath.is_file() and csv_mpath.is_file()

        zm = json.loads(zip_mpath.read_text(encoding="utf-8"))
        cm = json.loads(csv_mpath.read_text(encoding="utf-8"))

        assert zm["sha256"] == pair["zip_sha256"]
        assert zm["size_bytes"] == pair["zip_size"]
        assert cm["sha256"] == pair["csv_sha256"]
        assert cm["size_bytes"] == pair["csv_size"]
        assert cm["parent_archive_sha256"] == zm["sha256"]
        assert cm["parent_archive_filename"] == zm["original_filename"] == f"dexter-{req}.zip"
        assert cm["original_filename"] == f"dexter-{req}.csv"

        for field in (
            "dext3r_request_id",
            "station_id",
            "station_name",
            "network",
            "variable_id",
            "unit",
            "reference_period",
            "source_host",
        ):
            assert zm[field] == cm[field]
        assert zm["dext3r_request_id"] == req
        assert zm["station_id"] == pair["station_id"]
        assert zm["station_name"] == pair["station_name"]
        assert zm["network"] == pair["network"]
        assert zm["variable_id"] == pair["variable_id"]
        assert zm["unit"] == pair["unit"]
        assert zm["reference_period"] == pair["window"]
        assert zm["source_host"] == "simc.arpae.it"
        assert zm["transformations"] == [] and cm["transformations"] == []

        zip_bin = DEXT3R_RAW_DIR / f"dexter-{req}.zip"
        csv_bin = DEXT3R_RAW_DIR / f"dexter-{req}.csv"
        if csv_bin.is_file() and zip_bin.is_file():
            prov = verify_csv_against_manifest(
                csv_bin,
                csv_mpath,
                parent_zip_path=zip_bin,
                parent_zip_manifest_path=zip_mpath,
            )
            assert prov.csv_verified_against_manifest is True
            assert prov.parent_zip_verified_against_manifest is True
            assert prov.parent_archive_sha256_link_verified is True


def test_all_dext3r_zip_csv_manifest_pairs_chain_and_epistemic_consistency() -> None:
    """Verify every Dext3r ZIP/CSV manifest pair in data/raw/.../dext3r for SHA-256 chain & epistemic rules."""
    zip_manifests = sorted(DEXT3R_RAW_DIR.glob("dexter-*.zip.manifest.json"))
    csv_manifests = sorted(DEXT3R_RAW_DIR.glob("dexter-*.csv.manifest.json"))
    assert len(zip_manifests) == len(csv_manifests) >= 27

    zip_by_req = {p.name.removeprefix("dexter-").removesuffix(".zip.manifest.json"): p for p in zip_manifests}
    csv_by_req = {p.name.removeprefix("dexter-").removesuffix(".csv.manifest.json"): p for p in csv_manifests}
    assert set(zip_by_req) == set(csv_by_req)

    seen_series: set[tuple[str, str]] = set()
    network_counts: dict[str, int] = {}

    for req, zm_path in sorted(zip_by_req.items()):
        cm_path = csv_by_req[req]
        zm = json.loads(zm_path.read_text(encoding="utf-8"))
        cm = json.loads(cm_path.read_text(encoding="utf-8"))

        series_key = (zm["station_id"], zm["variable_id"])
        assert series_key not in seen_series, f"Duplicate Dext3r series manifest for {series_key}"
        seen_series.add(series_key)
        network_counts[zm["network"]] = network_counts.get(zm["network"], 0) + 1

        assert cm["parent_archive_sha256"] == zm["sha256"]
        assert cm["parent_archive_filename"] == zm["original_filename"] == f"dexter-{req}.zip"
        assert cm["original_filename"] == f"dexter-{req}.csv"
        assert zm["transformations"] == [] and cm["transformations"] == []
        assert zm["size_bytes"] > 0 and cm["size_bytes"] > 0

        for key in (
            "dext3r_request_id",
            "station_id",
            "station_name",
            "network",
            "variable_id",
            "unit",
            "reference_period",
            "epistemic_class",
            "source_host",
        ):
            assert zm[key] == cm[key]

        # Enforce systematic epistemic criterion: B13011 rainfall -> DIRECT_OBSERVATION;
        # B13226 rating-curve discharge -> OFFICIAL_DERIVED_PRODUCT
        if zm["variable_id"].endswith("/B13011"):
            assert zm["epistemic_class"] == "DIRECT_OBSERVATION"
        elif zm["variable_id"].endswith("/B13226"):
            assert zm["epistemic_class"] == "OFFICIAL_DERIVED_PRODUCT"
        else:
            pytest.fail(f"Unexpected Dext3r variable_id in {zm_path.name}: {zm['variable_id']}")

        zip_bin = DEXT3R_RAW_DIR / f"dexter-{req}.zip"
        csv_bin = DEXT3R_RAW_DIR / f"dexter-{req}.csv"
        if zip_bin.is_file() and csv_bin.is_file():
            prov = verify_csv_against_manifest(
                csv_bin,
                cm_path,
                parent_zip_path=zip_bin,
                parent_zip_manifest_path=zm_path,
            )
            assert prov.csv_verified_against_manifest is True
            assert prov.parent_zip_verified_against_manifest is True
            assert prov.parent_archive_sha256_link_verified is True

    # Full Secchia operational catalog: 15/15 simnpr + 11/11 idrtl9 + >=1 idrost control
    assert network_counts.get("simnpr") == 15
    assert network_counts.get("idrtl9") == 11
    assert network_counts.get("idrost", 0) >= 1


def test_multiblock_verbatim_raw_text_unforgeable_provenance_and_parent_zip_checks(
    tmp_path: Path,
) -> None:
    """Verify verbatim cell text, unforgeable provenance evidence, and 3-way CSV/ZIP verification states."""
    csv_text = _build_lugo_4block_csv()
    csv_path = tmp_path / "lugo_controlled_4block.csv"
    csv_path.write_text(csv_text, encoding="utf-8", newline="")
    zip_path = tmp_path / "lugo_controlled_4block.zip"
    zip_path.write_bytes(b"PK\x03\x04controlled-zip-fixture-bytes")

    # 1. Verbatim raw_value_text preserves leading/trailing whitespace without stripping
    parsed = parse_dext3r_multiblock_text(csv_text, source_name=csv_path.name)
    assert [r.raw_value_text for r in parsed.records] == ["48.62", " 0.0 ", "   ", "  18.07 "]
    assert [r.value for r in parsed.records] == [48.62, 0.0, None, 18.07]

    # 2. Duplicate/ordering bypass switches must NOT exist in production signature
    sig_val = inspect.signature(validate_and_audit_dext3r_multiblock_csv)
    sig_aud = inspect.signature(audit_dext3r_multiblock_csv_file)
    assert "reject_duplicate_dates" not in sig_val.parameters
    assert "reject_out_of_order_dates" not in sig_val.parameters
    assert "reject_duplicate_dates" not in sig_aud.parameters
    assert "reject_out_of_order_dates" not in sig_aud.parameters

    # 3. Forged provenance dict or direct VerifiedDext3rProvenance construction MUST fail closed
    with pytest.raises(Dext3rContractError, match="arbitrary dicts or forged objects are forbidden"):
        validate_and_audit_dext3r_multiblock_csv(
            parsed,
            window_start=date(2004, 1, 1),
            window_end=date(2004, 1, 4),
            provenance_evidence={"csv_verified_against_manifest": True, "computed_csv_sha256": "a" * 64},  # type: ignore[arg-type]
        )
    with pytest.raises(Dext3rContractError, match="cannot be constructed directly"):
        VerifiedDext3rProvenance(
            csv_verified_against_manifest=True,
            computed_csv_sha256="a" * 64,
            manifest_csv_sha256="a" * 64,
            actual_csv_size_bytes=10,
            csv_manifest_path="fake.manifest.json",
            parent_zip_verified_against_manifest=True,
            parent_archive_sha256_link_verified=True,
            computed_parent_zip_sha256="b" * 64,
            parent_zip_manifest_path="fake_zip.manifest.json",
            _token=object(),
        )

    # 4. Legacy flat-table entry point rejects 4-block ARPAE-SIMC as Dext3rUnsupportedFormatError
    with pytest.raises(Dext3rUnsupportedFormatError, match="no implicit flat-table fallback"):
        audit_dext3r_csv_file(csv_path, is_controlled_test_fixture=True)

    # 5. Without manifest_path -> PARTIALLY_ACQUIRED, all 3 verification flags False/None/None
    audit_no_manifest = audit_dext3r_multiblock_csv_file(
        csv_path,
        window_start=date(2004, 1, 1),
        window_end=date(2004, 1, 4),
    )
    assert audit_no_manifest.lifecycle_status.data_acquisition_status == DataAcquisitionStatus.PARTIALLY_ACQUIRED
    assert audit_no_manifest.sha256_verification["csv_verified_against_manifest"] is False
    assert audit_no_manifest.sha256_verification["parent_zip_verified_against_manifest"] is None
    assert audit_no_manifest.sha256_verification["parent_archive_sha256_link_verified"] is None
    assert audit_no_manifest.validated_flag_days_in_window == 0
    assert audit_no_manifest.days_without_quality_flag_in_window == 2

    # 6. CSV-only manifest check -> CSV True, parent ZIP None, parent link None (NEVER True!)
    csv_bytes = csv_path.read_bytes()
    zip_bytes = zip_path.read_bytes()
    csv_sha = hashlib.sha256(csv_bytes).hexdigest()
    zip_sha = hashlib.sha256(zip_bytes).hexdigest()

    csv_manifest = tmp_path / "lugo_controlled_4block.csv.manifest.json"
    csv_manifest.write_text(
        json.dumps(
            {
                "original_filename": csv_path.name,
                "size_bytes": len(csv_bytes),
                "sha256": csv_sha,
                "parent_archive_filename": zip_path.name,
                "parent_archive_sha256": zip_sha,
            }
        ),
        encoding="utf-8",
    )
    zip_manifest = tmp_path / "lugo_controlled_4block.zip.manifest.json"
    zip_manifest.write_text(
        json.dumps(
            {
                "original_filename": zip_path.name,
                "size_bytes": len(zip_bytes),
                "sha256": zip_sha,
            }
        ),
        encoding="utf-8",
    )

    audit_csv_only = audit_dext3r_multiblock_csv_file(
        csv_path,
        manifest_path=csv_manifest,
        window_start=date(2004, 1, 1),
        window_end=date(2004, 1, 4),
    )
    assert audit_csv_only.lifecycle_status.data_acquisition_status == DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED
    assert audit_csv_only.sha256_verification["csv_verified_against_manifest"] is True
    assert audit_csv_only.sha256_verification["parent_zip_verified_against_manifest"] is None
    assert audit_csv_only.sha256_verification["parent_archive_sha256_link_verified"] is None

    # 7. Full CSV + parent ZIP verification -> all 3 flags True
    audit_full_prov = audit_dext3r_multiblock_csv_file(
        csv_path,
        manifest_path=csv_manifest,
        parent_zip_path=zip_path,
        parent_zip_manifest_path=zip_manifest,
        window_start=date(2004, 1, 1),
        window_end=date(2004, 1, 4),
    )
    assert audit_full_prov.sha256_verification["csv_verified_against_manifest"] is True
    assert audit_full_prov.sha256_verification["parent_zip_verified_against_manifest"] is True
    assert audit_full_prov.sha256_verification["parent_archive_sha256_link_verified"] is True

    # 8. Negative provenance cases: partial ZIP args, tampered ZIP, mismatched parent_archive_sha256
    with pytest.raises(Dext3rContractError, match="must be provided together"):
        verify_csv_against_manifest(csv_path, csv_manifest, parent_zip_path=zip_path)

    bad_parent_link_manifest = tmp_path / "bad_link.csv.manifest.json"
    bad_parent_link_manifest.write_text(
        json.dumps(
            {
                "original_filename": csv_path.name,
                "size_bytes": len(csv_bytes),
                "sha256": csv_sha,
                "parent_archive_filename": zip_path.name,
                "parent_archive_sha256": "f" * 64,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(Dext3rContractError, match="Parent archive SHA-256 link mismatch"):
        verify_csv_against_manifest(
            csv_path,
            bad_parent_link_manifest,
            parent_zip_path=zip_path,
            parent_zip_manifest_path=zip_manifest,
        )

    tampered_zip = tmp_path / "lugo_controlled_4block.zip"
    tampered_zip.write_bytes(b"TAMPERED-ZIP-BYTES")
    with pytest.raises(Dext3rContractError, match="Parent ZIP SHA-256 mismatch"):
        verify_csv_against_manifest(
            csv_path,
            csv_manifest,
            parent_zip_path=tampered_zip,
            parent_zip_manifest_path=zip_manifest,
        )


def test_pettitt_excludes_incomplete_years_below_95pct_and_records_exclusions() -> None:
    """Verify years below 95% completeness are excluded from Pettitt annual aggregation and logged."""
    # Build 6 years (2004..2009): 5 full years + 2006 with only 120 valid days (~32.9%)
    rows: list[str] = []
    cur = date(2004, 1, 1)
    end = date(2009, 12, 31)
    while cur <= end:
        nxt = cur + timedelta(days=1)
        if cur.year == 2006 and cur.timetuple().tm_yday > 120:
            val_str = ""
        else:
            val_str = "2.0" if cur.year <= 2005 else "3.0"
        rows.append(f"{cur.isoformat()} 00:00:00+00:00,{nxt.isoformat()} 00:00:00+00:00,{val_str}")
        cur = nxt

    parsed = parse_dext3r_multiblock_text(
        _build_lugo_4block_csv(
            preamble_station="Baiso",
            value_header="Precipitazione cumulata giornaliera (KG/M**2)",
            rows=rows,
            station_rows=[
                "Baiso,simnpr,BAISO,REGGIO EMILIA,EMILIA-ROMAGNA,ITALY,550.0,10.605707,44.49907,SECCHIA"
            ],
            var_rows=["Precipitazione cumulata giornaliera,KG/M**2"],
        )
    )
    audit = validate_and_audit_dext3r_multiblock_csv(
        parsed,
        window_start=date(2004, 1, 1),
        window_end=date(2009, 12, 31),
        is_controlled_test_fixture=True,
    )
    pet = audit.pettitt_screening
    assert pet["role"] == "screening_only"
    assert pet["completeness_threshold_pct"] == 95.0
    assert pet["eligible_years_used"] == [2004, 2005, 2007, 2008, 2009]
    assert 2006 not in pet["eligible_years_used"]
    assert 2006 in pet["excluded_incomplete_years"]
    assert pet["excluded_incomplete_years"][2006]["reason"] == "COMPLETENESS_BELOW_95PCT"
    assert pet["excluded_incomplete_years"][2006]["valid_days"] == 120
    assert pet["complete_years_ge_95pct_count"] == 5
    assert pet["excluded_years_count"] == 1
    assert pet["n_years"] == 5


def test_multiblock_distinguishes_unsupported_format_vs_malformed_vs_contract_errors() -> None:
    """Verify explicit error taxonomy across UNSUPPORTED_FORMAT, MALFORMED, and semantic rejections."""
    # === A. Dext3rUnsupportedFormatError ===
    with pytest.raises(Dext3rUnsupportedFormatError, match="non-daily Dext3r interval"):
        parse_dext3r_multiblock_text(
            _build_lugo_4block_csv(rows=["2004-01-01 00:00:00+00:00,2004-01-01 01:00:00+00:00,12.5"])
        )
    with pytest.raises(Dext3rUnsupportedFormatError, match="non-daily Dext3r interval"):
        parse_dext3r_multiblock_text(
            _build_lugo_4block_csv(rows=["2004-01-01 00:00:00+00:00,2004-01-03 00:00:00+00:00,12.5"])
        )
    with pytest.raises(Dext3rUnsupportedFormatError, match="non-midnight daily UTC boundary"):
        parse_dext3r_multiblock_text(
            _build_lugo_4block_csv(rows=["2004-01-01 09:00:00+00:00,2004-01-02 09:00:00+00:00,12.5"])
        )
    with pytest.raises(Dext3rUnsupportedFormatError, match="multi-station Dext3r export"):
        parse_dext3r_multiblock_text(
            _build_lugo_4block_csv(
                station_rows=[
                    "Lugo,idrtl9,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,247.0,10.653654,44.43329,SECCHIA",
                    "Baiso,simnpr,BAISO,REGGIO EMILIA,EMILIA-ROMAGNA,ITALY,550.0,10.605707,44.49907,SECCHIA",
                ]
            )
        )
    with pytest.raises(Dext3rUnsupportedFormatError, match="multi-variable Dext3r export"):
        parse_dext3r_multiblock_text(
            _build_lugo_4block_csv(
                extra_header_cols="Livello idrometrico (M)",
                rows=["2004-01-01 00:00:00+00:00,2004-01-02 00:00:00+00:00,12.5,1.2"],
            )
        )
    with pytest.raises(Dext3rUnsupportedFormatError, match="Unsupported trailing station metadata header"):
        parse_dext3r_multiblock_text(
            _build_lugo_4block_csv(station_header="Nome,Rete,Comune,Provincia,Regione,Nazione,H,Lon,Lat,Bacino")
        )

    # === B. Dext3rMalformedFileError ===
    with pytest.raises(Dext3rMalformedFileError, match="Empty Dext3r CSV"):
        parse_dext3r_multiblock_text("   \n\n")
    with pytest.raises(Dext3rMalformedFileError, match="provider preamble"):
        parse_dext3r_multiblock_text(_build_lugo_4block_csv(provider="UNKNOWN-ORG"))
    with pytest.raises(Dext3rMalformedFileError, match="expected exactly 4 non-empty sections"):
        parse_dext3r_multiblock_text(_build_lugo_4block_csv(include_station_block=False))
    with pytest.raises(Dext3rMalformedFileError, match="expected exactly 4 non-empty sections"):
        parse_dext3r_multiblock_text(_build_lugo_4block_csv(include_var_block=False))

    for bad_num in ("NaN", "nan", "Inf", "-Inf", "infinity", "NOT_A_NUM"):
        with pytest.raises(Dext3rMalformedFileError, match="Non-finite|Non-numeric"):
            parse_dext3r_multiblock_text(
                _build_lugo_4block_csv(rows=[f"2004-01-01 00:00:00+00:00,2004-01-02 00:00:00+00:00,{bad_num}"])
            )

    for bad_st_row in (
        "Lugo,idrtl9,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,NaN,10.653654,44.43329,SECCHIA",
        "Lugo,idrtl9,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,247.0,Inf,44.43329,SECCHIA",
        "Lugo,idrtl9,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,247.0,10.653654,-Inf,SECCHIA",
        "Lugo,idrtl9,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,247.0,181.5,44.43329,SECCHIA",
        "Lugo,idrtl9,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,247.0,10.653654,91.0,SECCHIA",
        "Lugo,idrtl9,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,-9999.0,10.653654,44.43329,SECCHIA",
    ):
        with pytest.raises(Dext3rMalformedFileError, match="Non-finite|Out-of-range"):
            parse_dext3r_multiblock_text(_build_lugo_4block_csv(station_rows=[bad_st_row]))

    with pytest.raises(Dext3rMalformedFileError, match="not explicit UTC"):
        parse_dext3r_multiblock_text(
            _build_lugo_4block_csv(rows=["2004-01-01 00:00:00+01:00,2004-01-02 00:00:00+01:00,12.5"])
        )
    with pytest.raises(Dext3rMalformedFileError, match="Non-positive UTC interval"):
        parse_dext3r_multiblock_text(
            _build_lugo_4block_csv(rows=["2004-01-02 00:00:00+00:00,2004-01-01 00:00:00+00:00,12.5"])
        )
    with pytest.raises(Dext3rMalformedFileError, match="Inconsistent station name across blocks"):
        parse_dext3r_multiblock_text(_build_lugo_4block_csv(preamble_station="Baiso"))
    with pytest.raises(Dext3rMalformedFileError, match="Inconsistent unit across blocks"):
        parse_dext3r_multiblock_text(_build_lugo_4block_csv(value_header="Portata media giornaliera (M)"))

    parsed_dup = parse_dext3r_multiblock_text(
        _build_lugo_4block_csv(
            rows=[
                "2004-01-01 00:00:00+00:00,2004-01-02 00:00:00+00:00,12.5",
                "2004-01-01 00:00:00+00:00,2004-01-02 00:00:00+00:00,12.5",
            ]
        )
    )
    with pytest.raises(Dext3rMalformedFileError, match="Duplicate observation date"):
        validate_and_audit_dext3r_multiblock_csv(parsed_dup, is_controlled_test_fixture=True)

    parsed_unordered = parse_dext3r_multiblock_text(
        _build_lugo_4block_csv(
            rows=[
                "2004-01-03 00:00:00+00:00,2004-01-04 00:00:00+00:00,12.5",
                "2004-01-02 00:00:00+00:00,2004-01-03 00:00:00+00:00,11.0",
            ]
        )
    )
    with pytest.raises(Dext3rMalformedFileError, match="Out-of-order observation date"):
        validate_and_audit_dext3r_multiblock_csv(parsed_unordered, is_controlled_test_fixture=True)

    parsed_ok = parse_dext3r_multiblock_text(_build_lugo_4block_csv())
    with pytest.raises(Dext3rMalformedFileError, match="Invalid analytical window"):
        validate_and_audit_dext3r_multiblock_csv(
            parsed_ok,
            window_start=date(2005, 1, 1),
            window_end=date(2004, 1, 1),
            is_controlled_test_fixture=True,
        )

    # === C. Semantic & catalog contract rejections ===
    parsed_bad_unit = parse_dext3r_multiblock_text(
        _build_lugo_4block_csv(
            value_header="Portata media giornaliera (M)",
            var_rows=["Portata media giornaliera,M"],
        )
    )
    with pytest.raises(Dext3rContractError, match="Unit mismatch"):
        validate_and_audit_dext3r_multiblock_csv(parsed_bad_unit, is_controlled_test_fixture=True)

    parsed_level = parse_dext3r_multiblock_text(
        _build_lugo_4block_csv(
            value_header="Livello idrometrico (M)",
            var_rows=["Livello idrometrico,M"],
        )
    )
    with pytest.raises(Dext3rContractError, match="B13215 water level"):
        validate_and_audit_dext3r_multiblock_csv(parsed_level, is_controlled_test_fixture=True)

    parsed_ext = parse_dext3r_multiblock_text(
        _build_lugo_4block_csv(
            preamble_station="Tassone a Bagnolo",
            station_rows=[
                "Tassone a Bagnolo,fidupo,BAGNOLO IN PIANO,REGGIO EMILIA,EMILIA-ROMAGNA,ITALY,32.0,10.6525,44.77222,CROSTOLO"
            ],
        )
    )
    with pytest.raises(Dext3rContractError, match="does NOT match any entry in the official AdBPo Secchia target catalog"):
        validate_and_audit_dext3r_multiblock_csv(parsed_ext, is_controlled_test_fixture=True)

    parsed_bad_net = parse_dext3r_multiblock_text(
        _build_lugo_4block_csv(
            station_rows=[
                "Lugo,simnpr,PRIGNANO SULLA SECCHIA,MODENA,EMILIA-ROMAGNA,ITALY,247.0,10.653654,44.43329,SECCHIA"
            ]
        )
    )
    with pytest.raises(Dext3rContractError, match="does NOT match any entry in the official AdBPo Secchia target catalog"):
        validate_and_audit_dext3r_multiblock_csv(parsed_bad_net, is_controlled_test_fixture=True)


@pytest.mark.skipif(
    not (
        LUGO_CSV.is_file()
        and LUGO_ZIP.is_file()
        and BAISO_SIMNPR_CSV.is_file()
        and BAISO_SIMNPR_ZIP.is_file()
        and BAISO_IDROST_CSV.is_file()
        and BAISO_IDROST_ZIP.is_file()
    ),
    reason="Real Dext3r raw CSV/ZIP binaries are gitignored; executed locally (skipped in CI).",
)
def test_real_b2_pilot_trio_reproduces_independent_audit_and_baiso_overlap() -> None:
    """Local empirical regression: verifies all 6 real binaries + manifests and reproduces audit metrics."""
    # --- 1. Lugo (idrtl9, B13226, 2004-01-01..2025-12-31) ---
    lugo = audit_dext3r_multiblock_csv_file(
        LUGO_CSV,
        manifest_path=LUGO_MANIFEST,
        parent_zip_path=LUGO_ZIP,
        parent_zip_manifest_path=LUGO_ZIP_MANIFEST,
        window_start=date(2004, 1, 1),
        window_end=date(2025, 12, 31),
    )
    assert lugo.sha256_verification["csv_verified_against_manifest"] is True
    assert lugo.sha256_verification["parent_zip_verified_against_manifest"] is True
    assert lugo.sha256_verification["parent_archive_sha256_link_verified"] is True
    assert lugo.matched_catalog_station_id == "-/1065365,4443329/idrtl9"
    assert lugo.matched_catalog_variable_id == "0,0,86400/1,-,-,-/B13226"
    assert lugo.variable_kind == Dext3rVariableKind.DISCHARGE_DAILY
    assert lugo.total_rows_parsed == 8037
    assert lugo.out_of_window_rows_count == 1
    assert lugo.out_of_window_dates == ("2003-12-31",)
    assert lugo.in_window_rows_count == 8036
    assert lugo.valid_numeric_days_in_window == 8003
    assert lugo.explicit_empty_days_in_window == 33
    assert lugo.omitted_calendar_days_in_window == 0
    assert lugo.numeric_zero_days_in_window == 271
    assert lugo.duplicate_dates_count == 0
    assert lugo.validated_flag_days_in_window == 0
    assert lugo.days_without_quality_flag_in_window == 8003
    assert lugo.gap_metrics["missing_pct"] == 0.411
    assert lugo.gap_metrics["max_gap_days"] == 14
    assert lugo.gap_metrics["max_gap_span"] == "2021-09-13..2021-09-26"
    assert lugo.summary_stats["min"] == 0.0
    assert lugo.summary_stats["max"] == 329.46
    assert lugo.summary_stats["mean"] == pytest.approx(18.2946, abs=1e-4)
    assert lugo.extreme_and_negative_screening["negatives_count"] == 0
    assert lugo.pettitt_screening["role"] == "screening_only"
    assert lugo.pettitt_screening["complete_years_ge_95pct_count"] == 22
    assert lugo.pettitt_screening["excluded_years_count"] == 0
    assert lugo.pettitt_screening["p_approx"] == 0.8082
    assert lugo.temporal_coverage_status == Dext3rCoverageVerdict.QUANTITATIVE_COVERAGE_ADMISSIBLE
    assert lugo.anomaly_screening_status == Dext3rAnomalyScreeningStatus.REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES
    assert lugo.metrological_validation_status == Dext3rMetrologicalValidationStatus.PENDING_STATION_HISTORY_AND_METROLOGICAL_AUDIT
    assert lugo.lifecycle_status.data_acquisition_status == DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED
    assert lugo.lifecycle_status.data_quality_status == DataQualityStatus.QUANTITATIVELY_AUDITED_WITH_RESERVATIONS
    assert lugo.lifecycle_status.scientific_use_status == ScientificUseStatus.DIAGNOSTIC_AND_INVENTORY_ONLY
    assert lugo.lifecycle_status.model_approval_status == ModelApprovalStatus.EMPIRICAL_DIAGNOSTIC_UNAPPROVED
    assert lugo.lifecycle_status.scientific_data_or_model_approved_global is False

    # --- 2. Baiso simnpr (B13011, 2004-01-01..2025-12-31) ---
    baiso_sim = audit_dext3r_multiblock_csv_file(
        BAISO_SIMNPR_CSV,
        manifest_path=BAISO_SIMNPR_MANIFEST,
        parent_zip_path=BAISO_SIMNPR_ZIP,
        parent_zip_manifest_path=BAISO_SIMNPR_ZIP_MANIFEST,
        window_start=date(2004, 1, 1),
        window_end=date(2025, 12, 31),
    )
    assert baiso_sim.sha256_verification["csv_verified_against_manifest"] is True
    assert baiso_sim.sha256_verification["parent_zip_verified_against_manifest"] is True
    assert baiso_sim.sha256_verification["parent_archive_sha256_link_verified"] is True
    assert baiso_sim.matched_catalog_station_id == "-/1060571,4449907/simnpr"
    assert baiso_sim.matched_catalog_variable_id == "1,0,86400/1,-,-,-/B13011"
    assert baiso_sim.total_rows_parsed == 8037
    assert baiso_sim.valid_numeric_days_in_window == 8026
    assert baiso_sim.explicit_empty_days_in_window == 10
    assert baiso_sim.omitted_calendar_days_in_window == 0
    assert baiso_sim.numeric_zero_days_in_window == 5200
    assert baiso_sim.validated_flag_days_in_window == 0
    assert baiso_sim.days_without_quality_flag_in_window == 8026
    assert baiso_sim.gap_metrics["missing_pct"] == 0.124
    assert baiso_sim.gap_metrics["max_gap_days"] == 4
    assert baiso_sim.summary_stats["max"] == 131.4
    assert baiso_sim.summary_stats["mean"] == pytest.approx(2.3256, abs=1e-4)
    assert baiso_sim.pettitt_screening["complete_years_ge_95pct_count"] == 22
    assert baiso_sim.pettitt_screening["excluded_years_count"] == 0
    assert baiso_sim.pettitt_screening["p_approx"] == 1.0
    assert baiso_sim.temporal_coverage_status == Dext3rCoverageVerdict.QUANTITATIVE_COVERAGE_ADMISSIBLE
    assert baiso_sim.lifecycle_status.scientific_data_or_model_approved_global is False

    # --- 3. Baiso idrost (B13011, 2004-01-01..2023-12-31) ---
    baiso_idr = audit_dext3r_multiblock_csv_file(
        BAISO_IDROST_CSV,
        manifest_path=BAISO_IDROST_MANIFEST,
        parent_zip_path=BAISO_IDROST_ZIP,
        parent_zip_manifest_path=BAISO_IDROST_ZIP_MANIFEST,
        window_start=date(2004, 1, 1),
        window_end=date(2023, 12, 31),
    )
    assert baiso_idr.sha256_verification["csv_verified_against_manifest"] is True
    assert baiso_idr.sha256_verification["parent_zip_verified_against_manifest"] is True
    assert baiso_idr.sha256_verification["parent_archive_sha256_link_verified"] is True
    assert baiso_idr.matched_catalog_station_id == "-/1060570,4449907/idrost"
    assert baiso_idr.valid_numeric_days_in_window == 478
    assert baiso_idr.explicit_empty_days_in_window == 6827
    assert baiso_idr.omitted_calendar_days_in_window == 0
    assert baiso_idr.numeric_zero_days_in_window == 297
    assert baiso_idr.gap_metrics["missing_pct"] == 93.457
    assert baiso_idr.gap_metrics["max_gap_days"] == 6454
    assert baiso_idr.pettitt_screening["status"] == "INSUFFICIENT_YEARS"
    assert baiso_idr.pettitt_screening["eligible_years_used"] == [2005]
    assert 2006 in baiso_idr.pettitt_screening["excluded_incomplete_years"]
    assert baiso_idr.pettitt_screening["excluded_years_count"] == 19
    assert (
        baiso_idr.temporal_coverage_status
        == Dext3rCoverageVerdict.INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW
    )
    assert baiso_idr.lifecycle_status.scientific_data_or_model_approved_global is False

    # --- 4. Baiso simnpr vs idrost overlap regression (strictly merge_performed=False) ---
    sim_valid_2004_2023 = {
        obs.obs_date: obs.value
        for obs in baiso_sim.normalized_window_observations
        if obs.value is not None and obs.obs_date <= date(2023, 12, 31)
    }
    idr_valid_2004_2023 = {
        obs.obs_date: obs.value
        for obs in baiso_idr.normalized_window_observations
        if obs.value is not None
    }
    ov = compare_network_overlap(
        sim_valid_2004_2023,
        idr_valid_2004_2023,
        label_a="Baiso_simnpr",
        label_b="Baiso_idrost",
    )
    assert ov["merge_performed"] is False
    assert ov["overlap_days"] == 478
    assert ov["overlap_start"] == "2005-01-01"
    assert ov["overlap_end"] == "2006-04-30"
    assert ov["only_in_b_days"] == 0
    assert ov["exact_match_pct"] == 67.155
    assert ov["max_abs_diff"] == 76.0
    assert ov["pearson_r"] == pytest.approx(0.643233, abs=1e-5)

    ov_2005 = compare_network_overlap(
        {d: v for d, v in sim_valid_2004_2023.items() if d.year == 2005},
        {d: v for d, v in idr_valid_2004_2023.items() if d.year == 2005},
        label_a="Baiso_simnpr_2005",
        label_b="Baiso_idrost_2005",
    )
    assert ov_2005["overlap_days"] == 358
    assert ov_2005["pearson_r"] == pytest.approx(0.6307, abs=1e-4)
    assert sum(
        sim_valid_2004_2023[d] - idr_valid_2004_2023[d] for d in idr_valid_2004_2023 if d.year == 2005
    ) == pytest.approx(-445.6, abs=1e-6)

    ov_2006 = compare_network_overlap(
        {d: v for d, v in sim_valid_2004_2023.items() if d.year == 2006},
        {d: v for d, v in idr_valid_2004_2023.items() if d.year == 2006},
        label_a="Baiso_simnpr_2006",
        label_b="Baiso_idrost_2006",
    )
    assert ov_2006["overlap_days"] == 120
    assert ov_2006["exact_match_pct"] == 100.0
    assert ov_2006["mae"] == 0.0
    assert ov_2006["pearson_r"] == pytest.approx(1.0, abs=1e-6)
    assert ov_2006["merge_performed"] is False
