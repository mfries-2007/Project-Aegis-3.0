"""
Delta Request Signer
"""

import hashlib
import hmac


def sign(secret: str, message: str) -> str:
    return hmac.new(
        secret.encode(),
        message.encode(),
        hashlib.sha256,
    ).hexdigest()