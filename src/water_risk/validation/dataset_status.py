"""Explicit four-axis governance model separating dataset-level and model-level approval.

Strictly decouples dataset governance from model governance so that NO technical state
automatically implies scientific authorization or model approval:

  Dataset-level axes (DatasetGovernanceStatus):
    1. DATA_ACQUISITION_STATUS — physical availability & SHA-256 integrity (does NOT imply quality);
    2. DATA_QUALITY_STATUS     — quantitative & metrological checks (quantitative does NOT imply metrological);
    3. SCIENTIFIC_USE_STATUS   — authorized scientific uses (metrological validation does NOT
                                 auto-grant CALIBRATION_AUTHORIZED; requires explicit scope + authorization ref).

  Model-level axis (ModelGovernanceStatus):
    4. MODEL_APPROVAL_STATUS   — admissibility of a specific model/output (scientific use of a dataset
                                 does NOT automatically approve a model; requires explicit model approval ref
                                 AND global scientific_data_or_model_approved=True).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class GovernanceStatusError(ValueError):
    """Raised when an invalid or premature promotion across governance axes is attempted."""


class DataAcquisitionStatus(str, Enum):
    """Axis 1 (Dataset): Physical availability and cryptographic SHA-256 integrity."""

    NOT_ACQUIRED = "NOT_ACQUIRED"
    CATALOG_ONLY = "CATALOG_ONLY"
    PARTIALLY_ACQUIRED = "PARTIALLY_ACQUIRED"
    ACQUIRED_SHA256_VERIFIED = "ACQUIRED_SHA256_VERIFIED"
    SYNTHETIC_CONTROLLED_TEST_FIXTURE = "SYNTHETIC_CONTROLLED_TEST_FIXTURE"


class DataQualityStatus(str, Enum):
    """Axis 2 (Dataset): Technical, completeness, and metrological audit state."""

    UNAUDITED = "UNAUDITED"
    REJECTED_ANOMALOUS = "REJECTED_ANOMALOUS"
    SUSPENDED_PENDING_METADATA = "SUSPENDED_PENDING_METADATA"
    QUANTITATIVELY_AUDITED_WITH_RESERVATIONS = "QUANTITATIVELY_AUDITED_WITH_RESERVATIONS"
    QUANTITATIVELY_AUDITED_ADMISSIBLE = "QUANTITATIVELY_AUDITED_ADMISSIBLE"
    METROLOGICALLY_VALIDATED = "METROLOGICALLY_VALIDATED"


class ScientificUseStatus(str, Enum):
    """Axis 3 (Dataset): Explicitly authorized scientific uses (never auto-derived from Axis 1-2)."""

    PROHIBITED = "PROHIBITED"
    CONTROLLED_SOFTWARE_TEST_ONLY = "CONTROLLED_SOFTWARE_TEST_ONLY"
    DIAGNOSTIC_AND_INVENTORY_ONLY = "DIAGNOSTIC_AND_INVENTORY_ONLY"
    RESTRICTED_EMPIRICAL_WITH_CAVEATS = "RESTRICTED_EMPIRICAL_WITH_CAVEATS"
    CALIBRATION_AUTHORIZED = "CALIBRATION_AUTHORIZED"


class ModelApprovalStatus(str, Enum):
    """Axis 4 (Model): Admissibility of analytical/model outputs (distinct from dataset state)."""

    NOT_APPROVED = "NOT_APPROVED"
    CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL = "CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL"
    EMPIRICAL_DIAGNOSTIC_UNAPPROVED = "EMPIRICAL_DIAGNOSTIC_UNAPPROVED"
    EMPIRICAL_VALIDATED_APPROVED = "EMPIRICAL_VALIDATED_APPROVED"


@dataclass(frozen=True)
class DatasetGovernanceStatus:
    """Dataset-level 3-axis governance record (acquisition, quality, explicit scientific use)."""

    dataset_subject_id: str
    data_acquisition_status: DataAcquisitionStatus
    data_quality_status: DataQualityStatus
    scientific_use_status: ScientificUseStatus
    authorized_use_scope: str | None = None
    explicit_scientific_authorization_ref: str | None = None
    governance_rationale: str = ""

    def __post_init__(self) -> None:
        # 1. Controlled synthetic test fixtures stay strictly confined to software testing
        if self.data_acquisition_status == DataAcquisitionStatus.SYNTHETIC_CONTROLLED_TEST_FIXTURE:
            if self.scientific_use_status != ScientificUseStatus.CONTROLLED_SOFTWARE_TEST_ONLY:
                raise GovernanceStatusError(
                    f"Controlled test fixture {self.dataset_subject_id!r} must remain "
                    f"CONTROLLED_SOFTWARE_TEST_ONLY (got {self.scientific_use_status.value})."
                )
            return

        # Empirical datasets cannot masquerade as synthetic test fixtures
        if self.scientific_use_status == ScientificUseStatus.CONTROLLED_SOFTWARE_TEST_ONLY:
            raise GovernanceStatusError(
                f"Empirical dataset {self.dataset_subject_id!r} cannot use "
                f"CONTROLLED_SOFTWARE_TEST_ONLY."
            )

        # 2. Cannot claim any quality audit without acquired data
        if self.data_acquisition_status in {
            DataAcquisitionStatus.NOT_ACQUIRED,
            DataAcquisitionStatus.CATALOG_ONLY,
        } and self.data_quality_status != DataQualityStatus.UNAUDITED:
            raise GovernanceStatusError(
                f"{self.dataset_subject_id!r} has acquisition={self.data_acquisition_status.value} "
                f"and cannot claim quality={self.data_quality_status.value}."
            )

        # 3. Rejected or suspended series cannot be authorized for empirical or calibration use
        if self.data_quality_status in {
            DataQualityStatus.REJECTED_ANOMALOUS,
            DataQualityStatus.SUSPENDED_PENDING_METADATA,
        } and self.scientific_use_status in {
            ScientificUseStatus.RESTRICTED_EMPIRICAL_WITH_CAVEATS,
            ScientificUseStatus.CALIBRATION_AUTHORIZED,
        }:
            raise GovernanceStatusError(
                f"{self.dataset_subject_id!r} has quality={self.data_quality_status.value} "
                f"and cannot be authorized for {self.scientific_use_status.value}."
            )

        # 4. CALIBRATION_AUTHORIZED requires technical prerequisites AND explicit use-specific sign-off
        if self.scientific_use_status == ScientificUseStatus.CALIBRATION_AUTHORIZED:
            if (
                self.data_acquisition_status != DataAcquisitionStatus.ACQUIRED_SHA256_VERIFIED
                or self.data_quality_status != DataQualityStatus.METROLOGICALLY_VALIDATED
            ):
                raise GovernanceStatusError(
                    f"{self.dataset_subject_id!r} cannot be CALIBRATION_AUTHORIZED without "
                    f"ACQUIRED_SHA256_VERIFIED and METROLOGICALLY_VALIDATED "
                    f"(got acq={self.data_acquisition_status.value}, "
                    f"qual={self.data_quality_status.value})."
                )
            if not (self.authorized_use_scope and self.authorized_use_scope.strip()):
                raise GovernanceStatusError(
                    f"{self.dataset_subject_id!r} requires an explicit authorized_use_scope "
                    f"for CALIBRATION_AUTHORIZED (metrological validation alone is not sufficient)."
                )
            if not (
                self.explicit_scientific_authorization_ref
                and self.explicit_scientific_authorization_ref.strip()
            ):
                raise GovernanceStatusError(
                    f"{self.dataset_subject_id!r} requires an explicit_scientific_authorization_ref "
                    f"for CALIBRATION_AUTHORIZED (never derived automatically from technical axes)."
                )

    def to_dict(self) -> dict[str, object]:
        return {
            "dataset_subject_id": self.dataset_subject_id,
            "DATA_ACQUISITION_STATUS": self.data_acquisition_status.value,
            "DATA_QUALITY_STATUS": self.data_quality_status.value,
            "SCIENTIFIC_USE_STATUS": self.scientific_use_status.value,
            "authorized_use_scope": self.authorized_use_scope,
            "explicit_scientific_authorization_ref": self.explicit_scientific_authorization_ref,
            "governance_rationale": self.governance_rationale,
        }


@dataclass(frozen=True)
class ModelGovernanceStatus:
    """Model-level governance record strictly separated from dataset-level governance."""

    model_id: str
    input_dataset_governance: DatasetGovernanceStatus
    model_approval_status: ModelApprovalStatus
    scientific_data_or_model_approved_global: bool = False
    explicit_model_approval_ref: str | None = None

    def __post_init__(self) -> None:
        ds = self.input_dataset_governance

        # 1. Synthetic controlled test input can ONLY yield NOT_APPROVED or CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL
        if ds.data_acquisition_status == DataAcquisitionStatus.SYNTHETIC_CONTROLLED_TEST_FIXTURE:
            if self.model_approval_status not in {
                ModelApprovalStatus.NOT_APPROVED,
                ModelApprovalStatus.CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL,
            }:
                raise GovernanceStatusError(
                    f"Model {self.model_id!r} fed by controlled test fixture {ds.dataset_subject_id!r} "
                    f"cannot declare {self.model_approval_status.value}."
                )
            return

        # Empirical dataset cannot be tagged as controlled synthetic test output
        if self.model_approval_status == ModelApprovalStatus.CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL:
            raise GovernanceStatusError(
                f"Model {self.model_id!r} on empirical dataset {ds.dataset_subject_id!r} "
                f"cannot claim CONTROLLED_TEST_OUTPUT_NON_EMPIRICAL."
            )

        # 2. EMPIRICAL_VALIDATED_APPROVED requires dataset CALIBRATION_AUTHORIZED + global flag + explicit model ref
        if self.model_approval_status == ModelApprovalStatus.EMPIRICAL_VALIDATED_APPROVED:
            if ds.scientific_use_status != ScientificUseStatus.CALIBRATION_AUTHORIZED:
                raise GovernanceStatusError(
                    f"Model {self.model_id!r} cannot reach EMPIRICAL_VALIDATED_APPROVED while "
                    f"dataset scientific_use={ds.scientific_use_status.value}."
                )
            if not self.scientific_data_or_model_approved_global:
                raise GovernanceStatusError(
                    f"Model {self.model_id!r} cannot reach EMPIRICAL_VALIDATED_APPROVED while "
                    f"scientific_data_or_model_approved_global=False."
                )
            if not (self.explicit_model_approval_ref and self.explicit_model_approval_ref.strip()):
                raise GovernanceStatusError(
                    f"Model {self.model_id!r} requires an explicit_model_approval_ref for "
                    f"EMPIRICAL_VALIDATED_APPROVED (dataset scientific authorization does not "
                    f"automatically approve a model)."
                )

    def to_dict(self) -> dict[str, object]:
        return {
            "model_id": self.model_id,
            "MODEL_APPROVAL_STATUS": self.model_approval_status.value,
            "scientific_data_or_model_approved_global": self.scientific_data_or_model_approved_global,
            "explicit_model_approval_ref": self.explicit_model_approval_ref,
            "dataset_governance": self.input_dataset_governance.to_dict(),
        }


@dataclass(frozen=True)
class DatasetLifecycleStatus:
    """Unified 4-axis view preserving explicit separation between dataset and model governance."""

    subject_id: str
    data_acquisition_status: DataAcquisitionStatus
    data_quality_status: DataQualityStatus
    scientific_use_status: ScientificUseStatus
    model_approval_status: ModelApprovalStatus
    scientific_data_or_model_approved_global: bool = False
    authorized_use_scope: str | None = None
    explicit_scientific_authorization_ref: str | None = None
    explicit_model_approval_ref: str | None = None
    model_id: str | None = None
    governance_rationale: str = ""

    def __post_init__(self) -> None:
        # Delegate validation to the two strictly separated governance layers
        ds = DatasetGovernanceStatus(
            dataset_subject_id=self.subject_id,
            data_acquisition_status=self.data_acquisition_status,
            data_quality_status=self.data_quality_status,
            scientific_use_status=self.scientific_use_status,
            authorized_use_scope=self.authorized_use_scope,
            explicit_scientific_authorization_ref=self.explicit_scientific_authorization_ref,
            governance_rationale=self.governance_rationale,
        )
        ModelGovernanceStatus(
            model_id=self.model_id or f"unassigned_model_for_{self.subject_id}",
            input_dataset_governance=ds,
            model_approval_status=self.model_approval_status,
            scientific_data_or_model_approved_global=self.scientific_data_or_model_approved_global,
            explicit_model_approval_ref=self.explicit_model_approval_ref,
        )

    def to_dataset_governance(self) -> DatasetGovernanceStatus:
        return DatasetGovernanceStatus(
            dataset_subject_id=self.subject_id,
            data_acquisition_status=self.data_acquisition_status,
            data_quality_status=self.data_quality_status,
            scientific_use_status=self.scientific_use_status,
            authorized_use_scope=self.authorized_use_scope,
            explicit_scientific_authorization_ref=self.explicit_scientific_authorization_ref,
            governance_rationale=self.governance_rationale,
        )

    def to_model_governance(self) -> ModelGovernanceStatus:
        return ModelGovernanceStatus(
            model_id=self.model_id or f"unassigned_model_for_{self.subject_id}",
            input_dataset_governance=self.to_dataset_governance(),
            model_approval_status=self.model_approval_status,
            scientific_data_or_model_approved_global=self.scientific_data_or_model_approved_global,
            explicit_model_approval_ref=self.explicit_model_approval_ref,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "subject_id": self.subject_id,
            "dataset_level": {
                "DATA_ACQUISITION_STATUS": self.data_acquisition_status.value,
                "DATA_QUALITY_STATUS": self.data_quality_status.value,
                "SCIENTIFIC_USE_STATUS": self.scientific_use_status.value,
                "authorized_use_scope": self.authorized_use_scope,
                "explicit_scientific_authorization_ref": self.explicit_scientific_authorization_ref,
            },
            "model_level": {
                "model_id": self.model_id or f"unassigned_model_for_{self.subject_id}",
                "MODEL_APPROVAL_STATUS": self.model_approval_status.value,
                "scientific_data_or_model_approved_global": self.scientific_data_or_model_approved_global,
                "explicit_model_approval_ref": self.explicit_model_approval_ref,
            },
            "DATA_ACQUISITION_STATUS": self.data_acquisition_status.value,
            "DATA_QUALITY_STATUS": self.data_quality_status.value,
            "SCIENTIFIC_USE_STATUS": self.scientific_use_status.value,
            "MODEL_APPROVAL_STATUS": self.model_approval_status.value,
            "governance_rationale": self.governance_rationale,
        }
