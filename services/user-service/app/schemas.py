from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


KYC_STATUSES = ("unverified", "pending", "verified", "rejected")
DOCUMENT_TYPES = ("passport", "national_id", "drivers_license")


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    username: str
    email: EmailStr
    display_name: str | None = None
    status: str
    role: str = "trader"
    kyc_status: str = "unverified"
    created_at: datetime


class ProfileUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None

    @field_validator("display_name")
    @classmethod
    def normalize_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if (
            value.strip() != value
            or not any(character.isupper() for character in value)
            or not any(character.islower() for character in value)
            or not any(character.isdigit() for character in value)
        ):
            raise ValueError(
                "new_password must include upper, lower, and numeric characters and no surrounding whitespace"
            )
        return value



class AccountDeletionRequest(BaseModel):
    """Deletion is irreversible, so it re-enters the password.

    A borrowed session - a shared laptop, a stolen token - should not be enough to
    erase an account. The password is the one credential the token holder does not
    have.
    """

    password: str = Field(min_length=1, max_length=128)


class AuditEventResponse(BaseModel):
    id: UUID
    event_type: str
    actor_user_id: UUID | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    correlation_id: str | None = None
    result: str
    metadata: dict[str, Any] | None = None
    created_at: datetime


class KycSubmissionRequest(BaseModel):
    legal_name: str = Field(min_length=2, max_length=160)
    date_of_birth: date
    country: str = Field(min_length=2, max_length=2)
    document_type: Literal["passport", "national_id", "drivers_license"]
    document_number: str = Field(min_length=4, max_length=64)

    @field_validator("legal_name", "document_number")
    @classmethod
    def strip_values(cls, value: str) -> str:
        return value.strip()

    @field_validator("country")
    @classmethod
    def normalize_country(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("date_of_birth")
    @classmethod
    def validate_age(cls, value: date) -> date:
        today = date.today()
        if value >= today:
            raise ValueError("Date of birth must be in the past")
        age = today.year - value.year - ((today.month, today.day) < (value.month, value.day))
        if age < 18:
            raise ValueError("Applicant must be at least 18 years old")
        return value


class KycSubmissionResponse(BaseModel):
    id: UUID
    user_id: UUID
    legal_name: str
    country: str
    document_type: str
    document_last4: str
    status: str
    reviewer_note: str | None = None
    submitted_at: datetime
    reviewed_at: datetime | None = None


class KycStatusResponse(BaseModel):
    user_id: UUID
    kyc_status: str
    submission: KycSubmissionResponse | None = None


class NotificationItem(BaseModel):
    id: UUID
    event_type: str
    title: str
    message: str
    result: str
    resource_type: str | None = None
    resource_id: str | None = None
    created_at: datetime


class NotificationFeed(BaseModel):
    notifications: list[NotificationItem]
    next_before: datetime | None = None


class KycQueueItem(BaseModel):
    """A submission plus the identity an operator needs to act on it.

    The queue is joined to the user row on purpose: an operator reviewing documents
    should not have to cross-reference a UUID to know whose application it is.
    """

    id: UUID
    user_id: UUID
    username: str
    email: EmailStr
    user_status: str
    legal_name: str
    country: str
    document_type: str
    document_last4: str
    status: str
    reviewer_note: str | None = None
    submitted_at: datetime
    reviewed_at: datetime | None = None


class KycReviewRequest(BaseModel):
    status: Literal["verified", "rejected"]
    reviewer_note: str | None = Field(default=None, max_length=1000)


class KycReviewResponse(BaseModel):
    user_id: UUID
    kyc_status: str
    submission: KycSubmissionResponse
