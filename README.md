# Bank of Mom and Dad

A tiny, parent-operated family savings ledger. Children can see their money grow, transfer money to siblings, and pay the House; parents record real-world deposits and administer interest and matching contributions. It is not a bank, brokerage, payment processor, or connection to a financial institution.

**Status:** Local-first MVP implemented. No real external bank integrations.

## Build brief

- [Product specification](docs/PRODUCT.md): workflows, user experience, and defaults.
- [Ledger and accounting](docs/LEDGER.md): exact posting, matching, transfers, interest, and reconciliation rules.
- [Technical design](docs/TECHNICAL.md): schema, authorization, endpoints, deployment and privacy.
- [Implementation plan and acceptance tests](docs/IMPLEMENTATION.md): milestones and definition of done.
- [AGENTS.md](AGENTS.md): instructions for a coding agent starting implementation.

The source repository is public; deployed account data must be private and authenticated. Use fictional fixtures only. No actual family names, addresses, balances, bank account numbers, passwords, API keys, backups or deployment credentials belong in this repository, including historical commits.

## First build

Start with a mobile-first web application backed by a persistent server-side relational database. Read the ledger rules before implementing any write operation. Build the complete local demo using the synthetic fixtures and test cases described in the specification before deploying it anywhere. Production deployment, real account creation, credentials and funding are separate setup steps for the owner.

## Local implementation
See [local run instructions](README-LOCAL.md) for the implemented MVP, testing, migration notes and private deployment steps.
