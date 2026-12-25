<p align="center">
  <img src="static/art/hero.webp" alt="An engraved family entering a golden bank vault" width="800">
</p>

<h1 align="center">Bank of Mom &amp; Dad</h1>

<p align="center"><strong>Little savings. Big lessons.</strong></p>
<p align="center">A private, self-hosted family savings ledger that teaches children how money grows.</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#features">Features</a> ·
  <a href="README-LOCAL.md">Deployment</a> ·
  <a href="#development">Development</a>
</p>

Bank of Mom & Dad turns an allowance, a birthday gift, or money earned doing chores into a practical financial education. Children get their own accounts, see the effect of parent matching and compound interest, and make thoughtful choices about saving and spending. Parents manage the household ledger and handle all actual cash offline.

**Project status:** a working, local-first MVP intended for one household. It is not a financial institution, a real payment service, or a connection to any bank.

## See the bank

![A synthetic demo dashboard showing a fictional balance and illustrated savings portfolio](docs/images/demo-dashboard.jpg)

<p align="center"><em>Illustrated demo dashboard — fictional sample money, never real family records.</em></p>

<details>
<summary>See the sign-in screen and a mobile preview</summary>
<br>
<img src="docs/images/sign-in.jpg" alt="The bank's illustrated sign-in page" width="800">
<br>
<img src="docs/images/demo-mobile.jpg" alt="Mobile demo showing the savings balance and portfolio" width="320">
</details>

## How it works

Suppose a parent sets a **100% deposit match** and **5% annual percentage yield (APY)**.

| Action | Total interest-bearing savings | Spendable balance |
| --- | ---: | ---: |
| Starting balance | $0.00 | $0.00 |
| Parent records $100.00 in new savings and matches it | $200.00 | $100.00 |
| Child sends $25.00 of deposited principal to a sibling | $150.00 | $75.00 |

The sibling receives $25.00 but does **not** receive another match. The $25.00 corresponding parent match returns to parent funding. The match remains conditional forever; it earns interest but never becomes spendable. Credited interest and received funds are spent before deposited principal, and accrued interest is not forfeited when principal is removed. Only genuinely new external deposits verified by a parent receive a match; record returned/previously withdrawn cash as a non-matchable redeposit. Money remaining in either child's account earns interest. At 5% APY, $100 left untouched for a full year earns approximately $5 in interest. Daily accrual and monthly credits make that growth visible.

Four separate categories explain total savings: **deposited**, **received**, **parent match**, and **credited interest**. Lifetime awards and pending interest are shown separately, so children can distinguish money they have earned from money they can spend now.

## Features

| For children | For parents |
| --- | --- |
| Individual sign-in and personal account | Create and manage individual accounts |
| Illustrated savings portfolio and activity | Record offline deposits and withdrawals |
| Separate lifetime rewards and pending interest | Set APY and deposit-match percentage |
| Send money to siblings or the House | Review transfers and correct records using compensating entries |
| Review transfers before confirming | Export the household journal and reconcile the ledger |
| Change their own password | Reset passwords, pause transfers or disable accounts |

- **No overdrafts or duplicate matches.** Server-authorized, atomic ledger entries prevent a balance from going negative; retries cannot double-post.
- **Compound interest.** Daily accrual at an effective annual yield, monthly credits, and automatic catch-up if the server was offline.
- **Designed for families.** Responsive layouts, no external analytics or third-party UI assets, and original banknote-inspired artwork.
- **Safe-to-explore demo.** Fictional accounts, sibling and House counterparties are isolated from the other ledger accounts in development mode.

## Quick start

The fastest way to explore the project is on your own computer using Python 3.14 (the version used in CI), a virtual environment and the loopback address. No database service or cloud account is required.

> [!WARNING]
> The following setup intentionally uses **development-only** HTTP and simplified passwords. Use fictional names, balances and test passwords only. Never expose this mode to the internet or use it to track actual money.

```sh
git clone https://github.com/cnberry/bank-of-mom-and-dad.git
cd bank-of-mom-and-dad
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

# Dedicated, private development storage outside the source checkout.
export BANK_DEV=1
export BANK_DATA="${XDG_DATA_HOME:-$HOME/.local/share}/family-bank-dev"
export BANK_NETWORK="127.0.0.0/8"
export BANK_HOSTS="localhost,127.0.0.1"

python manage.py demo
gunicorn --workers 1 --threads 4 --bind 127.0.0.1:8080 wsgi:app
```

1. Open [http://127.0.0.1:8080/setup](http://127.0.0.1:8080/setup) and create a fictional parent account. The setup screen closes after the first admin is created.
2. Sign in as that parent to explore the administrator screen, or choose **Try the demo account** on the sign-in screen to explore the fictional child dashboard.
3. To explore a transfer, send a small amount to Demo friend or Demo House. The sample data persists locally after restart. Re-running the demo command will not reset existing balances.

For an existing test installation, sign in at [http://127.0.0.1:8080/login](http://127.0.0.1:8080/login). Press Ctrl+C in the terminal to stop the service.

### Deploy privately

For a household deployment, follow the [local deployment guide](README-LOCAL.md). The normal mode requires HTTPS, a private bootstrap code and stronger passwords. Use a distinct, protected data directory, a trusted local network, a specific listening address, a host allowlist, and restricted backups. Do not publish the service or forward its port to the internet.

## Architecture

```
Browser (responsive HTML/CSS, form submissions)
                 │
          Flask / Gunicorn
     authorization · CSRF · sessions
                 │
     SQLite append-only journal (WAL)
  events · signed legs · daily accrual
                 │
       Local backup / reconciliation
```

The server owns every monetary calculation. Posted money is integer cents; rates are basis points; fractional interest uses high-precision decimal arithmetic. Each journal event has balanced signed legs and an idempotency key. Immutable lot movements track the conditional match at each deposit’s original rate, including rounding and reversal. Corrections create new entries instead of editing history. SQLite is deliberately configured for a single-household, single-worker deployment with serialized writes; it is not an enterprise banking architecture.

### Repository map

| Path | Purpose |
| --- | --- |
| [bank.py](bank.py) | Ledger engine, schema, business rules, authentication and web routes |
| [wsgi.py](wsgi.py) | Application entry point |
| [manage.py](manage.py) | Local bootstrap, demo seeding, interest catch-up, backup and reconciliation |
| [templates/](templates/) and [static/](static/) | Responsive, server-rendered interface and original art |
| [test_bank.py](test_bank.py), [test_dev.py](test_dev.py) | Accounting, authorization and development-isolation tests |
| [docs/LEDGER.md](docs/LEDGER.md) | Posting rules and interest model |
| [docs/PRODUCT.md](docs/PRODUCT.md) | Original product brief |
| [docs/TECHNICAL.md](docs/TECHNICAL.md) | Original target technical design, with implementation notes |
| [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md) | Original acceptance criteria and current scope |

## Development

Use the virtual environment from the quick start. All automated tests use disposable databases and fictional fixtures.

```sh
python -m unittest -v test_bank test_dev
```

Optional browser smoke tests exercise both desktop and mobile layouts, parent setup and deposit matching, child enrollment, transfers, demo isolation and role boundaries:

```sh
python -m pip install playwright
python -m playwright install chromium
CHROMIUM="$(python -c 'from playwright.sync_api import sync_playwright; p=sync_playwright().start(); print(p.chromium.executable_path); p.stop()')" python browser_test.py
CHROMIUM="$(python -c 'from playwright.sync_api import sync_playwright; p=sync_playwright().start(); print(p.chromium.executable_path); p.stop()')" python browser_demo_test.py
```

GitHub Actions runs the unit and integration suites for pushes and pull requests. The browser suite is currently run locally.

## Scope, privacy and limitations

This release is a small household prototype, not a production-certified financial service. It uses USD and a fixed America/Los_Angeles accounting timezone. Multi-household tenancy, a standalone JSON API, MFA, encrypted off-device backup automation and public hosting are not provided. See the [deployment guide](README-LOCAL.md) for operating details.

The repository contains source code, product documents and fictional examples only. Keep all actual names, balances, credentials, data exports, backup files and deployment secrets outside Git, including screenshots and issue reports. Never reuse development passwords. The private ledger is not a public GitHub Pages site.

Bug reports and suggested improvements are welcome through [GitHub Issues](https://github.com/cnberry/bank-of-mom-and-dad/issues); use synthetic reproduction steps, never private household information.

**License:** No standalone license has been selected. Public visibility is not a grant of open-source licensing rights.
