# Run locally

Implemented with Python/Flask, Argon2, Gunicorn and SQLite. SQLite is deliberately used instead of a standalone PostgreSQL server: one private household, a single Gunicorn worker with threads, WAL, BEGIN IMMEDIATE for serialized reads/writes, constraints and immutable ledger events/legs. A larger deployment should migrate to PostgreSQL.

```sh
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
export BANK_DATA="$HOME/.local/share/bank-of-mom-and-dad"
.venv/bin/python manage.py prepare
.venv/bin/python -m unittest -v test_bank
```

Configure a private LAN IP and CIDR and trusted DNS/IP hosts in BANK_NETWORK and BANK_HOSTS, and run Gunicorn using TLS certificates from the private data directory; never bind to all interfaces. Restrict access to your home network (no port forwarding, reverse tunnel, public hosting or firewall changes). Install the private CA certificate using a trusted offline/verified channel on clients; do not bypass certificate warnings. Request setup via /setup with the private bootstrap token; after creating the first admin, /setup returns 404. Use a separate individual account for each child. No actual accounts or balances are included.

Run `.venv/bin/python manage.py admin` on the server for additional admin accounts (interactive). `manage.py accrue` catches up all completed dates; authenticated dashboard reads and writes also catch up on demand. `manage.py reconcile` verifies balanced events, nonnegative child buckets and database integrity. `manage.py backup` takes an online SQLite snapshot, checks integrity and retains the last 14 backups in the mode-0700 data folder. Restore only while service stopped: preserve existing database and WAL/SHM files, copy a tested backup, then run reconcile before restarting. Backups remain on the local disk; arrange encrypted off-device backups privately if desired.

Current MVP: admin and individual child login, deposit and matching, peer and House transfer, cash withdrawal, adjustments/reversals, interest catch-up, lifetime figures, account management, CSV export, reconciliation and backups. Browser UI and forms, not fully separate JSON API. CSV is household-scoped, activity currently unfiltered. TLS and backup configuration are private host setup, separate from public source.

Optional browser smoke test: install Playwright into a separate test environment with the app dependencies; run `CHROMIUM=/path/to/chromium python browser_test.py`. Uses only a temporary synthetic database and loopback test server (no real family data). Tests enrollment rejection without a valid token, login, deposit/match, mobile and desktop widths, transfers, role isolation, and logout.

Service startup: enable a systemd user service and maintenance timer. Without user lingering, the service starts with the user's login session and may stop on logout/reboot until the user logs in. No global settings should be changed implicitly. Keep the CA signing key mode 0600 outside Git and inaccessible to application/maintenance services (systemd InaccessiblePaths). Store the CA signing key offline or otherwise protected if long-term certificate renewal is needed. Local backups are permission-restricted but are not a substitute for encrypted off-device backups.
