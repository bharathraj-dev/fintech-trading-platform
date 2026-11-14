from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def validate_password_strength(value: str) -> str:
    """The one password rule, shared by registration, reset and change.

    A reset that accepted a weaker password than registration would be a way to
    downgrade an account's own policy, so every entry point uses this.
    """
    if (
        value.strip() != value
        or not any(character.isupper() for character in value)
        or not any(character.islower() for character in value)
        or not any(character.isdigit() for character in value)
    ):
        raise ValueError("password must include upper, lower, and numeric characters and no surrounding whitespace")
    return value


class RegistrationRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized.replace("_", "a").isalnum() or not all(character.isalnum() or character == "_" for character in normalized):
            raise ValueError("username must contain only letters, numbers, and underscores")
        return normalized

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    # token_urlsafe(32) is 43 characters; the ceiling only stops a caller posting a
    # megabyte at the digest function.
    refresh_token: str = Field(min_length=16, max_length=256)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    username: str
    email: EmailStr
    status: str
    # Traders are the default; only operators see the review console, and the
    # endpoints behind it re-check the role on the row rather than trusting this.
    role: str = "trader"
    # NULL until the address is proven. The console uses it to offer a resend rather
    # than nagging a trader who has already confirmed.
    email_verified_at: datetime | None = None
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    # The long-lived half. Kept opaque on purpose: nothing but the auth service ever
    # reads it, and treating it as a JWT would invite clients to inspect it.
    refresh_token: str
    refresh_expires_at: datetime
    user: UserResponse


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    issued_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    # True for the session that authenticated this request, so the UI can label it
    # instead of offering to sign the reader out of the page they are on.
    current: bool = False


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


class EmailVerificationConfirm(BaseModel):
    token: str = Field(min_length=16, max_length=256)


class ActionTokenResponse(BaseModel):
    # Worded identically whether or not the address has an account, so the endpoint
    # cannot be used to enumerate registered traders.
    message: str
    # Populated only when AUTH_EXPOSE_ACTION_TOKENS is on, because this platform has
    # no mail transport to deliver the link with.
    token: str | None = None
