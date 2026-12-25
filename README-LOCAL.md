# Private deployment and operations

Implemented with Python/Flask, Argon2, Gunicorn and SQLite. SQLite is deliberately used instead of a standalone PostgreSQL server: one private household, a single Gunicorn worker with threads, WAL, BEGIN IMMEDIATE for serialized reads/writes, constraints and immutable ledger events/legs. A larger deployment should migrate to PostgreSQL.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
unset BANK_DEV
export BANK_DATA="${XDG_DATA_HOME:-$HOME/.local/share}/bank-of-mom-and-dad"
.venv/bin/python manage.py prepare
.venv/bin/python -m unittest -v test_bank test_dev
```

Configure a private LAN IP/CIDR and trusted DNS/IP hosts in `BANK_NETWORK` and `BANK_HOSTS`. These settings must reflect your own trusted network. This example shows the required configuration placeholders; substitute your own values and privately provision a server certificate whose SAN covers the chosen host.

```sh
# Substitute actual private-network values and private certificate paths.
export BANK_NETWORK='<trusted-private-cidr>'
export BANK_HOSTS='<private-hostname>,<private-ip>'
.venv/bin/gunicorn --workers 1 --threads 4 \
  --bind '<private-ip>:8443' \
  --certfile '<private-server-cert.pem>' --keyfile '<private-server-key.pem>' wsgi:app
```

Do not run the above with literal placeholders. Never bind to all interfaces. Restrict access to your home network (no port forwarding, reverse tunnel, public hosting or firewall changes). Install the private CA certificate using a trusted offline/verified channel on clients; do not bypass certificate warnings. Request setup via /setup with the private bootstrap token; after creating the first admin, /setup returns 404. Use a separate individual account for each child. No actual accounts or balances are included. The bootstrap token file is not a password; read it privately on the host, never publish it, and remove it after setup. The setup route closes even if the file remains.

Run `.venv/bin/python manage.py admin` on the server for additional admin accounts (interactive). `manage.py accrue` catches up all completed dates; authenticated dashboard reads and writes also catch up on demand. `manage.py reconcile` verifies balanced events, nonnegative child buckets and database integrity. `manage.py backup` takes an online SQLite snapshot, checks integrity and retains the last 14 backups in the mode-0700 data folder. Restore only while service stopped: preserve existing database and WAL/SHM files, copy a tested backup, then run reconcile before restarting. Backups remain on the local disk; arrange encrypted off-device backups privately if desired.

Current MVP: admin and individual child login, deposit and forever-conditional matching, exact lot-based match forfeiture, peer and House transfer, cash withdrawal, adjustments/reversals, interest catch-up, lifetime figures, account management, CSV export, reconciliation and backups. Browser UI and forms, not fully separate JSON API. CSV is household-scoped, activity currently unfiltered. TLS and backup configuration are private host setup, separate from public source.

Optional browser smoke test: install Playwright into a separate test environment with the app dependencies; run `CHROMIUM=/path/to/chromium python browser_test.py`. Uses only a temporary synthetic database and loopback test server (no real family data). Tests enrollment rejection without a valid token, login, deposit/match, mobile and desktop widths, transfers, role isolation, and logout.

Service startup: enable a systemd user service and maintenance timer. Without user lingering, the service starts with the user's login session and may stop on logout/reboot until the user logs in. No global settings should be changed implicitly. Keep the CA signing key mode 0600 outside Git and inaccessible to application/maintenance services (systemd InaccessiblePaths). Store the CA signing key offline or otherwise protected if long-term certificate renewal is needed. Local backups are permission-restricted but are not a substitute for encrypted off-device backups.

### Optional LAN-only development mode

For development on a trusted private LAN only, set `BANK_DEV=1` and use a separate data directory whose name ends in `-dev`. Bind to the specific private IP and retain configured CIDR and host restrictions. Plain HTTP, non-secure session cookies, and token-free first-admin enrollment are intentional **development-only** behavior. Do not enter actual family information, balances, or reused passwords. The banner distinguishes this mode visibly; once an admin is created, setup still closes. Normal mode sets a secure session cookie and requires the bootstrap code; the operator must configure TLS at the Gunicorn listener. Switch back by stopping your dev instance and starting your secure instance against its own private data directory. Never copy dev or production data to the public repo.

Development mode accepts any nonempty test password (including a single character) for setup, child accounts and password changes/resets. Passwords are still hashed. Production mode retains its original minimum-length and maximum-length constraints.

Development-only first-time child enrollment: a parent/operator can provision an unclaimed child in the private database with a random placeholder password, `claimed=False`, and no ledger entries. A child selects only their unclaimed account from the login page, creates a nonempty password and signs in. The claim is atomic and single-use; once claimed, only the authenticated child or parent reset can change the password. This intentional dev-only self-selection is not suitable for real accounts on a shared/untrusted network. Production does not expose the claim route and existing accounts are marked claimed by default during migration.

A dev-only demo account can be provisioned via `BANK_DEV=1 BANK_DATA=/absolute/path/example-dev python manage.py demo` with fictional money, a separate demo sibling, House, clearing and funding ledgers. Use the login page's **Try the demo account** button, or the intentionally public demo credentials `demo` / `demo` (not a real account). Real children cannot transact with or see demo recipients; real household balances, journal exports and admin user lists exclude demo entries. A journal event cannot mix demo and family accounts. The secure production app never permits demo login.


## Configuration reference

| Variable | Meaning |
| --- | --- |
| `BANK_DATA` | Absolute private directory for SQLite data, generated session secret and bootstrap code. Set it explicitly. |
| `BANK_DEV` | Only the value `1` enables relaxed development mode; omit or unset for normal mode. |
| `BANK_NETWORK` | Allowed client CIDR (default loopback IPv4). |
| `BANK_HOSTS` | Comma-separated accepted request hosts, without spaces (default `localhost,127.0.0.1`). |

The application checks both client address and Host header. The normal session cookie requires TLS, but the application itself is not a TLS endpoint: terminate TLS at the private Gunicorn listener. No reverse proxy or public deployment configuration is provided. Do not set broad network allowlists, trust arbitrary forwarded headers, or expose the port beyond a trusted home network. All app data is local and must be protected by OS permissions. The current accounting timezone is America/Los_Angeles and currency is USD.

The live app computes interest on authenticated reads and writes as needed. Schedule `manage.py accrue`, `manage.py backup` and periodic `manage.py reconcile` under the same unprivileged user and matching data environment. Test backups separately before relying on them.

The conditional-match schema migration is additive and preserves historical journal entries and posted balances. Take a verified SQLite backup before deploying. Reconciliation now also checks remaining deposit and match lots. No automatic expiry or vesting. See [ledger rules](docs/LEDGER.md#legacy-migration).
