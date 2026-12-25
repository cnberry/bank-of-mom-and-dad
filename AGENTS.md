# Agent instructions

This repository is the implementation specification for **Bank of Mom and Dad**.

1. Read README.md and all four docs before implementing. Product requirements and ledger rules take precedence over framework convenience.
2. Start from the implementation milestones. Keep work incremental but finish an end-to-end usable demo. Test through the actual browser workflows; report what could not be verified.
3. Treat posted money as integer cents, rates as basis points, and interest as high-precision decimal. Use the append-only balanced journal; never overwrite balances or bypass authorization. All money-changing operations are atomic, idempotent and auditable.
4. Preserve separate deposit, received, match and interest balances and lifetime totals. Only parent-recorded new external deposits match; transfers do not. Use exactly the defined APY and catch-up rules.
5. Public repository means **code and sanitized docs only**. Never commit real family data, names, balances, passwords, tokens, exports, DB dumps, credentials, private logs or production screenshots. Use fictional fixtures. No open registration, shared password, external money movement, or default production credentials. Do not deploy or import real finances without owner authorization.
6. Prefer a simple, maintainable mobile-first full-stack implementation over unnecessary architecture. Track decisions and any deviation from the specification in the repo, and update tests accordingly.
7. Before calling work complete, run local tests, exercise mobile and desktop UI, verify ledger reconciliation and permissions, and provide setup instructions and known limitations.
