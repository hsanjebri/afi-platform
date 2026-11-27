"""Password hashing (argon2id), password policy and token hashing."""
import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from modules.identity.contract import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, InvalidInput

_hasher = PasswordHasher()  # library defaults: argon2id
_dummy_hash: str | None = None


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """False on a mismatch or an unusable hash; never raises for those."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def check_policy(password: str) -> None:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise InvalidInput(
            f"Le mot de passe doit contenir entre {MIN_PASSWORD_LENGTH} et {MAX_PASSWORD_LENGTH} caractères."
        )
    if not password.strip():
        raise InvalidInput("Le mot de passe ne peut pas être composé uniquement d'espaces.")


def verify_dummy(password: str) -> None:
    """Spend one verification against a throwaway hash, so an unknown account costs as much as a wrong password."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = _hasher.hash(secrets.token_urlsafe(16))
    verify_password(_dummy_hash, password)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
