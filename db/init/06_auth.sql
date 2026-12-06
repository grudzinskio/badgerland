-- Accounts and token-signing keys for the auth service (services/auth).
-- Idempotent, so it can also be applied by hand to an existing database.
SET client_min_messages = warning;

CREATE SCHEMA IF NOT EXISTS auth;

CREATE TABLE IF NOT EXISTS auth.users (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email          text NOT NULL,
  password_hash  text NOT NULL,          -- argon2id
  role           text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
  created_at     timestamptz NOT NULL DEFAULT now(),
  last_login_at  timestamptz
);

-- Emails are unique regardless of case.
CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_key ON auth.users (lower(email));

-- RSA keys for signing JWTs (RS256). The auth service creates one on first start;
-- the newest is used for signing, and all are published at /auth/jwks.json so
-- tokens signed with an older key still verify after a rotation. Kept in the
-- database (not .env) so several auth replicas share them.
CREATE TABLE IF NOT EXISTS auth.signing_keys (
  kid              text PRIMARY KEY,
  private_key_pem  text NOT NULL,
  public_jwk       jsonb NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now()
);
