# Target technical design

> **Original design brief, not the current implementation contract.** The implemented single-household MVP deliberately uses Python, Flask server-rendered forms, Argon2, Gunicorn and SQLite WAL instead of TypeScript/PostgreSQL/Docker. It uses integer IDs, a fixed USD/accounting timezone, a private local data directory, and the actual routes in [bank.py](../bank.py). The [deployment guide](../README-LOCAL.md) describes the implemented configuration. API routes, multi-household architecture, MFA, and encrypted off-device automation below are design targets rather than shipped functionality.

## 1. Recommended architecture

Use a small full-stack application with server-rendered/mobile-first pages and JSON handlers: TypeScript, a mature full-stack framework, PostgreSQL, a SQL migration tool, and a well-maintained password-auth/session library. Choose supported versions at implementation time and pin dependencies with a lockfile. A local Docker Compose setup (app + Postgres) is ideal for development. SQLite may be used for a single-process local demo only if concurrency and persistence are demonstrably safe, but use PostgreSQL for the deployable MVP. Do not implement your own cryptography.

This app cannot safely be a public static GitHub Pages site with balances in JavaScript/localStorage. Public repository contains code and docs only; authenticated server plus database are private. Deploy behind HTTPS to a suitable host with a persistent private database, scheduled jobs, backups, and server-side secret configuration. Hosting choice is not a requirement and no infrastructure cost or production deployment is authorized by this spec.

## 2. Data model

Use UUID primary keys; all monetary quantities posted are bigint cents, rates integer basis points, high-precision accrued cents numeric/decimal with explicit precision, timestamps timestamptz. Scope each entity by household_id (even MVP one household); enforce composite foreign keys/ownership checks.

| Table | Fields (minimum) |
|---|---|
| households | id, display_name, timezone, currency, created_at |
| users | id, household_id, login_alias_normalized unique in household, display_name, role CHILD/ADMIN, password_hash, active, must_change_password, transfer_enabled, created_at |
| sessions | id or token_hash, user_id, created_at, expires_at, last_seen_at, revoked_at (or secure framework equivalent) |
| accounts | id, household_id, owner_user_id nullable, kind CHILD/HOUSE/EXTERNAL_CLEARING/PARENT_FUNDING, active, interest_enabled |
| account_balances | account_id, bucket, posted_cents, updated_at; unique account/bucket, child bucket >=0; optional materialized cache |
| journal_events | id, household_id, event_type, actor_user_id nullable (system job), effective_at, processed_at, effective_local_date, memo, idempotency_key, request_hash, reversal_of nullable, rate_bps nullable, metadata (minimal structured data) |
| journal_legs | id, event_id, account_id, bucket, signed_cents, currency; enforce same household and balanced event at commit |
| interest_state | account_id, accrued_decimal_cents, last_accrued_local_date, updated_at |
| interest_daily | account_id, local_date, balance_cents, APY_bps, prior_accrued_decimal_cents, accrued_delta_decimal_cents, remainder; unique account/date |
| interest_postings | account_id, month (YYYY-MM), event_id unique; unique account/month |
| policy_history | id, household_id, kind APY/MATCH, rate_bps, effective_at, changed_by, created_at |
| audit_events | id, household_id, actor_user_id, action, target_id, sanitized metadata, created_at |

A unique index on actor/household/operation/idempotency key; unique reversal per original; no cascade deletion of ledger events. Idempotency for system work uses durable keys (e.g. account/month). Use appropriate indexes on journal legs account and event, effective date and actor. For user deletion, disable instead and preserve ledger. No public child profile, DOB, external bank identifiers or identifying info required.

## 3. Routes and API contract

Use server-side sessions and authorization checks on every route. Suggested paths (exact framework can vary):

| Method / route | Role | Purpose |
|---|---|---|
| GET /login, POST /auth/login, POST /auth/logout | Everyone / session | Sign-in and sign-out |
| GET /app | Child | Balance, breakdown, APY, current interest and match, recent activity |
| GET /api/me/balance | Child | Current account snapshot and rate |
| GET /api/me/transactions?cursor&kind | Child | Paginated own transaction history |
| GET /api/recipients | Child | Active same-household siblings' aliases and House; no balances |
| POST /api/transfers/preview | Child | Validate chosen recipient and amount; return preview, no mutation |
| POST /api/transfers | Child | Idempotent authenticated transfer; atomic server calculation |
| GET /admin, GET /api/admin/accounts | Admin | Household overview |
| POST /api/admin/deposits/preview, POST /api/admin/deposits | Admin | Preview & record new-money deposit/match or separately identified opening balance |
| POST /api/admin/withdrawals | Admin | Record an offline payout |
| POST /api/admin/transfers | Admin | Audited transfer on behalf of specified child |
| POST /api/admin/reversals, POST /api/admin/adjustments | Admin | Compensating posts / explicit corrections |
| GET/POST /api/admin/policies | Admin | Read or schedule new rates |
| POST /api/admin/users, PATCH /api/admin/users/:id, POST /api/admin/users/:id/reset | Admin | Provision, disable and reset |
| GET /api/admin/export?account&from&to | Admin | CSV report, no-store |
| GET /api/admin/reconcile | Admin | Ledger health/reconciliation report |
| Internal scheduled job | System only | Catch up interest and monthly posting |

Preview endpoints are advisory; mutations revalidate under lock and must report a policy/amount change before using a different displayed match or balance. No mutation via GET. Successful response includes receipt_id and updated authorized balance in cents; errors are structured with safe code/message. 400 invalid request, 401 unauthenticated, 403 role/ownership, 409 concurrent/duplicate-key mismatch, 422 insufficient funds. Use appropriate non-revealing 404/403 for foreign accounts. Store optional memo as plain text with length limits and encode on display.

## 4. Authentication and security

- Individual child aliases and memorable unique passphrases (minimum 8 characters for children, encourage 3 random words); admin has independent strong passphrase (minimum 14, ideally 16+), optional MFA if supported. No shared family password. No default credentials in production. An optional separate site-level access gateway is defense in depth, not a replacement for individual identities.
- Store only salted adaptive password hashes using a maintained Argon2id/bcrypt implementation with appropriate settings. Use established framework auth or secure session implementation; unpredictable opaque server-side session tokens and Secure, HttpOnly, SameSite cookies; rotate on login; expiration/inactivity; invalidate after password reset/disable. Never log passwords or tokens. Allow paste/password managers.
- Rate limit on account + IP (e.g. 5 failures per 15 minutes with progressive backoff); generic error strings; avoid lockout abuse. Admin recovery using one-time short-lived bootstrap/reset secret stored privately, not a default public password or open setup page. Force change on reset, invalidate other sessions. No child email required.
- Require server-side role/household/account authorization, valid CSRF token or verified same-origin protection for cookie-based state-changing requests; no permissive CORS; strict validation, escaped rendering, CSP, parameterized DB access, secure headers, no data in query strings or public caches. Response cache-control no-store for authenticated data. Protect and rate-limit scheduled endpoints; do not expose DB or administrative actions publicly.
- Use TLS and encrypted backups, least-privileged app and DB credentials, secrets only in environment/secret manager. Keep logs minimal; use synthetic data in CI. Authentication required even on mobile. All actual child names/aliases/passwords configured after private deployment, not in source.
- Admin must be authenticated and can see full ledger but not plaintext passwords; explicit review for destructive or money-changing operations. Match, APY and balance edits always validated server-side. Child can never use admin endpoints even by modifying URL, request, JS or IDs.
- Private data exports are owner-only; avoid third-party analytics, fonts or scripts that can leak activity. Public code must not include secrets, personal data, generated statements or live DB snapshots; .gitignore and CI secret scanning. Public GitHub visibility does not imply app visibility.

## 5. Operations

- Provide .env.example with variable names only (DATABASE_URL, SESSION_SECRET, etc.), .gitignore, versioned migrations, seed script that refuses production, reproducible local startup, sample test accounts with fictional names and generated/locally supplied passwords.
- Bootstrap first admin through an interactive CLI or one-time secret, not a public registration page. Configure household timezone, currency, APY, match and child aliases in private admin UI. No real values in public files.
- Daily interest job should use explicit timezone and durable dedupe. Prefer an internal job scheduler or private queue/cron, and catch-up code on authenticated reads/writes (no unauthenticated endpoint). Document how to run the job locally.
- Automated nightly encrypted DB backups, restricted access, rotation, tested restore. Restore procedure validates balances and ledger before reopening withdrawals or transfers; no backups in GitHub.
- GitHub Actions CI: dependency install with pinned lockfile, type check, lint, schema migrations against disposable DB, accounting unit/integration and browser end-to-end tests. Do not publish real-data screenshots or exports in artifacts. Health check generic and does not expose financial data.
- Production checklist: correct private URL, HTTPS, no public data/endpoints, secrets, owner-created accounts, confirm rates, backup/restore, security tests, and approval before any production launch or loading real records.
