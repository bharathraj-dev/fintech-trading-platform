from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from common.settings import ServiceSettings


class TokenManager:
    def __init__(self, settings: ServiceSettings) -> None:
        self.settings = settings
        self._private_key, self._public_key = self._load_keys(settings)

    @staticmethod
    def _load_keys(settings: ServiceSettings) -> tuple[str, str]:
        if settings.jwt_private_key and settings.jwt_public_key:
            return settings.jwt_private_key.get_secret_value(), settings.jwt_public_key
        if settings.jwt_private_key_file and settings.jwt_public_key_file:
            private_path = Path(settings.jwt_private_key_file)
            public_path = Path(settings.jwt_public_key_file)
            if private_path.is_file() and public_path.is_file():
                return private_path.read_text(encoding="utf-8"), public_path.read_text(encoding="utf-8")
        if settings.environment != "development" or not settings.auth_allow_ephemeral_keys:
            raise ValueError("JWT_PRIVATE_KEY and JWT_PUBLIC_KEY are required outside explicitly enabled local development")
        return TokenManager._ephemeral_pair()

    @staticmethod
    def _ephemeral_pair() -> tuple[str, str]:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_pem = private_key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
        public_pem = private_key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
        return private_pem, public_pem

    def issue(self, user_id: UUID, session_id: UUID) -> tuple[str, datetime]:
        issued_at = datetime.now(timezone.utc)
        expires_at = issued_at + timedelta(seconds=self.settings.jwt_access_token_ttl_seconds)
        claims: dict[str, Any] = {
            "sub": str(user_id),
            "jti": str(session_id),
            "iss": self.settings.jwt_issuer,
            "aud": self.settings.jwt_audience,
            "iat": issued_at,
            "exp": expires_at,
        }
        return jwt.encode(claims, self._private_key, algorithm="RS256"), expires_at

    def decode(self, token: str) -> dict[str, Any]:
        return jwt.decode(token, self._public_key, algorithms=["RS256"], issuer=self.settings.jwt_issuer, audience=self.settings.jwt_audience)


class TokenVerifier:
    def __init__(self, settings: ServiceSettings) -> None:
        self.settings = settings
        self._public_key = self._load_public_key(settings)

    @staticmethod
    def _load_public_key(settings: ServiceSettings) -> str:
        if settings.jwt_public_key:
            return settings.jwt_public_key
        if settings.jwt_public_key_file:
            public_path = Path(settings.jwt_public_key_file)
            if public_path.is_file():
                return public_path.read_text(encoding="utf-8")
        if settings.environment == "development" and settings.auth_allow_ephemeral_keys:
            # Local development without a shared key pair: each process generates
            # its own, so tokens only verify within a single process. Tests inject
            # one shared verifier into app.state instead of relying on this.
            return TokenManager._ephemeral_pair()[1]
        raise ValueError(
            "JWT_PUBLIC_KEY is required for token verification outside explicitly enabled local development"
        )

    def decode(self, token: str) -> dict[str, Any]:
        return jwt.decode(token, self._public_key, algorithms=["RS256"], issuer=self.settings.jwt_issuer, audience=self.settings.jwt_audience)