"""RS256 signing keys, stored in auth.signing_keys so every auth replica shares them."""

import json
import uuid
from dataclasses import dataclass

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from psycopg import AsyncConnection

ALGORITHM = "RS256"


@dataclass(frozen=True)
class SigningKey:
    kid: str
    private_key: rsa.RSAPrivateKey
    public_jwk: dict


@dataclass(frozen=True)
class KeySet:
    signing: SigningKey            # newest key: signs new tokens
    public_jwks: list[dict]        # every key's public half: verifies tokens

    def public_key(self, kid: str):
        for jwk in self.public_jwks:
            if jwk["kid"] == kid:
                return jwt.PyJWK(jwk, algorithm=ALGORITHM).key
        return None


def _new_key() -> tuple[str, str, dict]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    kid = uuid.uuid4().hex
    pem = private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk.update({"kid": kid, "alg": ALGORITHM, "use": "sig"})
    return kid, pem, jwk


async def load_or_create_keys(conn: AsyncConnection) -> KeySet:
    """Load the keys, creating the first one if there is none.

    An advisory lock stops two replicas starting at once from both creating a key.
    """
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('badgerland-auth-signing-keys'))")
        cur = await conn.execute(
            "SELECT kid, private_key_pem, public_jwk FROM auth.signing_keys ORDER BY created_at DESC, kid"
        )
        rows = await cur.fetchall()
        if not rows:
            kid, pem, jwk = _new_key()
            await conn.execute(
                "INSERT INTO auth.signing_keys (kid, private_key_pem, public_jwk) VALUES (%s, %s, %s)",
                (kid, pem, json.dumps(jwk)),
            )
            rows = [{"kid": kid, "private_key_pem": pem, "public_jwk": jwk}]

    newest = rows[0]
    private_key = serialization.load_pem_private_key(newest["private_key_pem"].encode(), password=None)
    return KeySet(
        signing=SigningKey(newest["kid"], private_key, newest["public_jwk"]),
        public_jwks=[r["public_jwk"] for r in rows],
    )
