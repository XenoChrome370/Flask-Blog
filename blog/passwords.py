"""Verify legacy Werkzeug password hashes used by the Flask app."""
import hashlib
import hmac


def check_legacy_password(encoded, password):
    if not encoded or password is None:
        return False
    if encoded.startswith('pbkdf2:'):
        return _check_pbkdf2(encoded, password)
    if encoded.startswith('scrypt:'):
        return _check_scrypt(encoded, password)
    return False


def _split_hash(encoded):
    try:
        method, salt, hashval = encoded.split('$', 2)
    except ValueError:
        return None
    return method, salt, hashval


def _check_pbkdf2(encoded, password):
    parsed = _split_hash(encoded)
    if not parsed:
        return False
    method, salt, hashval = parsed
    parts = method.split(':')
    if len(parts) < 2:
        return False
    hash_name = parts[1]
    try:
        iterations = int(parts[2]) if len(parts) > 2 else 260000
    except ValueError:
        return False
    try:
        digest = hashlib.pbkdf2_hmac(
            hash_name,
            password.encode('utf-8'),
            salt.encode('utf-8'),
            iterations,
        ).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, hashval)


def _check_scrypt(encoded, password):
    parsed = _split_hash(encoded)
    if not parsed or not hasattr(hashlib, 'scrypt'):
        return False
    method, salt, hashval = parsed
    parts = method.split(':')
    try:
        n = int(parts[1]) if len(parts) > 1 else 32768
        r = int(parts[2]) if len(parts) > 2 else 8
        p = int(parts[3]) if len(parts) > 3 else 1
    except ValueError:
        return False
    try:
        digest = hashlib.scrypt(
            password.encode('utf-8'),
            salt=salt.encode('utf-8'),
            n=n,
            r=r,
            p=p,
            dklen=64,
        ).hex()
    except (ValueError, TypeError, MemoryError):
        return False
    return hmac.compare_digest(digest, hashval)
