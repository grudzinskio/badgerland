# Auth service

Accounts and JWT access tokens. Python 3.13, FastAPI, psycopg 3, argon2 password hashing, PyJWT.
The web app reaches it through the [gateway](../gateway/README.md) at `/auth/*`.

```bash
docker compose up -d auth                    # from the repo root; debug port http://localhost:8003
docker compose run --rm auth pytest          # tests
docker compose exec auth python -m app.manage promote you@example.com   # make an admin
docker compose exec -it auth python -m app.manage create-admin admin    # admin with a username; asks for a password
docker compose exec auth python -m app.manage list                      # list accounts
```

## Endpoints

| Method and path | Access | What it does |
|-----------------|--------|--------------|
| `POST /auth/register` | public | `{"email", "password"}` (8–128 characters). 201 with the user, 409 if the email is taken (case-insensitive), 403 if sign-ups are closed (`ALLOW_REGISTRATION=false`). |
| `POST /auth/login` | public | `{"email", "password"}` → `{"access_token", "token_type": "bearer", "expires_in", "user"}`. `email` may also be a username made with `create-admin`. 401 "Invalid email or password" for either a wrong password or an unknown email. |
| `GET /auth/me` | token | The signed-in user. |
| `GET /auth/jwks.json` | public | Public keys for verifying tokens (JSON Web Key Set). |
| `GET /auth/users` | admin | All accounts. |
| `PATCH /auth/users/{id}` | admin | `{"role": "user" \| "admin"}`. You can't change your own role. |
| `GET /health` | public | Database check. |

## Tokens

- **RS256** (RSA signatures). Only this service holds the private key; the gateway, and any
  future service, verifies tokens with the public keys from `/auth/jwks.json`. Nothing else
  needs a shared secret.
- Claims: `sub` (user id), `email`, `role` (`user` or `admin`), `iss` = `badgerland-auth`,
  `aud` = `badgerland`, `iat`, `exp`. The token header carries `kid`, the signing key's id.
- Lifetime: `TOKEN_TTL_MINUTES` (default 720, 12 hours). There are no refresh tokens; sign in
  again when it expires. The role is fixed in the token, so a role change takes effect at the
  next sign-in.
- **Signing keys** live in `auth.signing_keys` (see `db/init/06_auth.sql`). The service creates
  one on first start, guarded by an advisory lock so several replicas don't each make one. All
  replicas share it. To rotate, insert a new key; the newest signs, and older ones stay in the
  JWKS so existing tokens still verify.

## Passwords

argon2id with the library's recommended parameters, rehashed on login if the parameters change.
Unknown emails are checked against a dummy hash so a failed login takes the same time either way.
The [gateway](../gateway/README.md#rate-limits) rate-limits logins per IP and per account
(5 a minute), which stops password guessing. There is no email verification.

## Making the first admin

Either register in the web app (or with `POST /auth/register`) and promote the account:

```bash
docker compose exec auth python -m app.manage promote you@example.com
```

or create an admin with a plain username, which needs no sign-up (and works with
`ALLOW_REGISTRATION=false`). Running it again resets the password:

```bash
docker compose exec -it auth python -m app.manage create-admin admin          # asks for the password
echo 'the-password' | docker compose exec -T auth python -m app.manage create-admin admin --password-stdin
```

Sign in with `admin` as the username; the panel then shows **Usage stats**. A short password
like `admin123` is fine on your own machine, but **use a long random one on a public server**:
it's the first thing anyone would try.

## Configuration (environment)

| Variable | Default |
|----------|---------|
| `DATABASE_URL` | required (set by compose from `.env`) |
| `TOKEN_TTL_MINUTES` | `720` |
| `ALLOW_REGISTRATION` | `true` (`false` closes sign-ups; existing accounts still sign in) |
| `DB_POOL_MAX` | `10` |

## Tests

`tests/conftest.py` creates a throwaway `auth_test` database from `db/init/*.sql` and drops it
afterwards. The tests cover registration, validation, hashing, login, token verification against
the JWKS, tampered and expired tokens, key reuse across restarts, the admin endpoints,
`create-admin` with a username, and closed sign-ups.
