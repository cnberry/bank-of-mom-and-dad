# Ledger and accounting rules

## 1. Core invariants

Use integer cents for posted money, and arbitrary-precision decimal arithmetic for rates and unposted interest. No JavaScript floating-point arithmetic for money or binary floating-point rate calculations. Never accept frontend-provided balances, rate values, roles, calculated matches or posting timestamps as authoritative.

The ledger is append-only and double-entry. Each journal event has at least two signed legs; signed cents sum to zero globally for the event. A positive leg in a child's bucket increases the amount owed to the child. An offset to House, external cash/clearing or parent funding ensures conservation. The parent funding and external clearing counterparties may have signed balances; children may never have a negative spendable bucket or total. House is excluded from child savings/interest, not shown to children except their own House payments.

Child buckets (the conditional match is interest-bearing but never spendable):
- `DEPOSIT`: remaining own deposited money.
- `RECEIVED`: remaining money received from another child (no new match).
- `MATCH`: remaining parent contribution.
- `INTEREST`: remaining credited interest.

Total savings = sum of the four posted buckets. Spendable balance = DEPOSIT + RECEIVED + INTEREST, excluding MATCH. Pending interest is tracked outside spendable ledger and displayed separately. Lifetime deposit/match/interest figures are cumulative net awards of those event categories (including compensating reversals) and do not decrease on spending. Label them "lifetime" distinct from remaining bucket totals. Optionally show separate lifetime transfers received/sent.

Ledger is the source of truth. A cached balance or summary is allowed only if updated in the same ACID transaction, and reconciled against journal legs. No direct balance edits. Validate positive whole cent amount within a documented configurable cap (e.g. $100,000 per operation for demo); reject NaN, negative values, fractional cents, scientific notation, overflows, blank input and self transfers.

## 2. Event posting

All writes include a client-generated idempotency key unique per actor/operation; store a canonical request hash and response. Reusing it with the identical request returns the original receipt; mismatch returns a conflict. Record actor ID, effective server timestamp, event type, amount and event ID. A transaction posting and all associated legs and cache updates commit together.

### External deposit and parent match

For deposit `D` cents, match in basis points `m`, compute match `M = round_half_up(D * m / 10000)` cents. 100% = 10000 bps. Rates are decimal/bps validated, configurable from 0 to 100% by default (support up to 500% if desired, with explicit admin confirmation); match rate is captured on deposit event. Example $20 deposit @ 100% → $20 deposit + $20 match. Match applied only to explicitly eligible new outside money recorded by admin. One journal event with separate positive deposit/match legs and respective negative external cash/parent funding legs. Store immutable external reference if supplied, note and applied rate. No duplicate match on retry, transfer, interest, reversal or import. Parents verify that deposits are genuinely new external cash; previously withdrawn money is not eligible for a new match; use the non-matchable opening/redeposit operation to record it. Match is never vested: the original principal and its associated match form a deposit lot, and spending principal forfeits its matching portion while leaving already accrued interest untouched.

### Sibling transfer, House payment and withdrawal

One event atomically debits the sender and credits the recipient. Debit using deterministic order: RECEIVED, INTEREST, then DEPOSIT (oldest principal lot first). MATCH is not a spendable funding source. Remove corresponding match to parent funding in the same journal event; the recipient gets only the spending amount. For each lot, remaining match = round_half_up(remaining principal × original award / original principal), so repeated partial withdrawals converge to the same total and a fully depleted lot removes the full award. Sibling recipient credits RECEIVED regardless of sender's source; it must not be categorized as new deposit, match or interest, and no match is generated. Historical match/interest awards for sender remain recorded separately. A House payment credits House; an administered cash withdrawal credits external clearing. No overdraft.

Before any write, authenticate/authorize actor, validate recipient active and distinct from sender, ensure transfers enabled, ensure completed prior-day accrual is caught up, then lock relevant rows in deterministic account-ID order and reread available balance. For every concurrent write, use serializable transactions or row locks with retry on conflicts. Idempotency is enforced by a unique DB constraint, not by UI alone.

### Corrections
Lot movements are append-only and tied to the same event. Reversal restores/removes the exact original lot movements; if subsequent activity makes that invalid, reverse later receipts first or use a documented non-matchable correction. Direct MATCH corrections are disallowed; negative principal corrections remove corresponding match. Full reversals are admin-only with a reason and original event ID. A reversal has opposite legs, posted now, and no matching trigger. Check recipient/sender buckets can support reversal without negative balances. If spending makes reversal impossible, show a clear error; require a separate documented correction with explicit preview and counterparty, not a silent negative balance. Admin non-matchable credit or debit adjustments must use an explicit bucket, offset parent funding, and audit reason; no deleting or rewriting events. Reversals link to original event and can only be applied once. Historical daily closes remain fixed; separate compensating interest adjustments are possible when needed. No backdating by default.

### Legacy migration

The conditional-match upgrade does not rewrite existing journal entries or change prior posted balances. It reconstructs remaining FIFO deposit lots from prior ledger activity. Historical matching excess left by the old spendable-match policy is preserved, attached to the remaining oldest principal as a separately tracked grandfathered bonus and released only when that lot is exhausted, or locked as legacy savings if no principal remains. Future partial removals preserve the actual original receipt rate rather than applying the excess as a higher matching rate. Future new lots use their original award ratio; migration does not retroactively forfeit match or interest. Legacy receipts with non-reconstructable principal movements require a documented correction, not an automatic reversal. Reconciliation verifies lot sums and proportions as well as journal legs.

## 3. Interest

**APY** is effective annual percentage yield with daily compounding on a fixed 365-day basis. A 5% APY is `0.05` (500 basis points). Use a decimal library with at least 24 digits of precision:

```
daily_rate = (1 + APY)^(1/365) - 1
daily_accrual = (eligible_posted_balance_cents_at_close + accrued_unposted_cents) * daily_rate
accrued_unposted_cents += daily_accrual
```

Eligible posted balance is all four child buckets at each local day's close; no House interest. Include accrued but unposted interest in the base to achieve compounding without making it spendable. Accrue only through completed local calendar dates for each account (household timezone, configured privately, default America/Los_Angeles). On a leap day still use 365 as the exponent denominator; state fixed basis in settings. Do not count the current incomplete day; a transaction recorded today affects today's closing balance. Closed/disabled logins do not erase money; interest accrues until an explicit account closure or zero balance.

Monthly credit: after processing the last local date of a calendar month, post the floor of accrued cents to INTEREST, offset parent funding, and carry the fractional remainder forward. This avoids negative fractional remainder and rounding every day. Show "Interest earned since last credit" (rounded down to spendable-cent precision for child). Exact log of daily accrual, applied rate and close balance for audit; monthly posted interest is distinct from pending.

### Scheduling and missed runs

Maintain an account/date unique accrual record and an account/month unique monthly interest posting. Use rate history effective the next local day at midnight, not retroactively. Deposit matching uses per-event effective match rate immediately for future deposits, unless the administrator explicitly schedules it. Each mutation and balance read must catch up incomplete historical processing under the same serialization discipline (a scheduler can call the same routine daily). Process completed dates strictly in order, reconstruct the end-of-day posted balance from events, accrue, post interest for completed months with a unique period key, persist fractional remainder. If the app is offline for 45 days it must backfill once and produce the same result as uninterrupted operation. Scheduled monthly posting uses the effective month-end boundary in the ledger and an actual processing timestamp; it must affect subsequent days' reconstructed balances. Normal user/admin events use server-local current date only, and any correction uses present date. For backfill while other writes occur, lock account, capture server time and avoid exposing partial accruals. The server is authoritative about timezone and effective dates.

### Worked examples

Synthetic opening balances = $0. Assume 100% match, 5% APY.

- A deposits $20.00 → deposit $20.00, match $20.00, total $40.00, spendable $20.00.
- A sends $7.50 to B → A deposit $12.50, match $12.50, total $25.00, spendable $12.50. B received $7.50, available $7.50, no match.
- B pays House $2.00 → B received $5.50, House receives $2.00. Combined total savings is $30.50; lifetime match awarded to A remains $20.00.
- $100.00 closing balance at 5.00% APY for 365 completed days with no other events, before sub-cent carry, accrues $5.00 effective annual interest. Monthly credits plus exact carried accrual should reconcile to $5.00 within one cent, not $5.12 (nominal 5%/365 is not APY).
- A $10.00 deposit with 50% match creates $15.00 total; a transfer of $10.00 **does not** create $5.00 match.

## 4. Reporting and audit

Statement lines must reconcile: Beginning total savings + deposits + match + received + posted interest + adjustments - outbound transfers - house payments - withdrawals - forfeited match = ending total savings. Spendable excludes the conditional match. Lifetime totals exclude transfers from award categories. Display UTC timestamps formatted in household timezone; include effective dates for backfilled accrual. Every admin change, login reset, posting, correction, setting change and account disable is auditable; never put plaintext passwords, session tokens, real data or secrets into the log. CSV exports escape spreadsheet formulas (prefix cells beginning =, +, -, @ when text) and are authenticated/no-store. Keep private backup and restore documentation; reconcile ledger event sums and child bucket non-negativity in a database validation job after restore.
