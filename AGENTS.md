# Agent instructions

This repository contains the working single-household MVP of **Bank of Mom and Dad** and its original design briefs.

1. Read README.md, README-LOCAL.md and the four design docs before making changes. Treat the current code and tests as the implemented contract, preserve the ledger rules, and document deliberate design deviations.
2. Work incrementally from the current code and tests. Preserve end-to-end usability. Test through the actual browser workflows; report what could not be verified.
3. Treat posted money as integer cents, rates as basis points, and interest as high-precision decimal. Use the append-only balanced journal; never overwrite balances or bypass authorization. All money-changing operations are atomic, idempotent and auditable.
4. Preserve separate deposit, received, match and interest balances and lifetime totals. Only parent-recorded new external deposits match; transfers do not. Use exactly the defined APY and catch-up rules.
5. Public repository means **code and sanitized docs only**. Never commit real family data, names, balances, passwords, tokens, exports, DB dumps, credentials, private logs or production screenshots. Use fictional fixtures. No open registration, shared password, external money movement, or default production credentials. Simplified setup, self-claim and seeded demo are allowed only in explicitly enabled isolated development storage; never for real data. Do not deploy or import real finances without owner authorization.
6. Prefer a simple, maintainable mobile-first full-stack implementation over unnecessary architecture. Track decisions and any deviation from the specification in the repo, and update tests accordingly.
7. Before calling work complete, run local tests, exercise mobile and desktop UI, verify ledger reconciliation and permissions, and provide setup instructions and known limitations.
