# Product specification

> Original product brief. The working local MVP implements the core workflows; remaining details such as additional statement filters and richer controls are design goals. See the [README](../README.md) for current scope. Development-only setup, child claim and demo flows are deliberately excluded from normal household mode.

## 1. Purpose

Give children a simple experience of managing savings, earning compound interest, receiving a parent match, and spending or transferring money. The actual cash is handled offline by parents; the website is a record of what the parents owe each child. It never initiates real bank or card payments.

- **Working name:** Bank of Mom and Dad
- **Audience:** Children and their parents.
- **Currency:** USD, two decimal places; display dollars and cents.
- **Device:** A phone, tablet or desktop browser. No app installation needed.

## 2. Roles and permissions

| Capability | Child | Bank admin (parent) |
|---|---|---|
| Sign in via an individual alias and memorable password | Own account | Separate admin account |
| See current balance, breakdown, APY and own activity | Own only | All accounts |
| Transfer available funds to another active child or House | Own funds only | May record a transfer on behalf of a child (audited) |
| Record external cash deposit or withdrawal | No | Yes |
| Set APY and match percentage | No | Yes |
| Provision users, reset passwords, disable accounts | No | Yes |
| Export, reconcile, reverse or correct a posting | No | Yes |

No public sign-up; no permission for a child to change their balance, transfer on behalf of someone else, see another child's balance or impersonate an admin. Children can see recipient names/aliases but not recipient account history. House is the recipient for family purchases or repayments, not a child and not an interest-bearing account.

Support multiple named parent admin accounts under the same household if desired; one admin is enough for MVP. Never use a shared global password.

## 3. Child experience

### Login
A friendly logo and one short sign-in screen: username/alias, password, show/hide control, sign in. Provide generic errors. All accounts are created privately by an admin. A child who forgets their password asks a parent for a reset.

### Dashboard (one screen)
- Main balance in large type: **Total savings**; separately display **Spendable now**, excluding conditional match.
- A compact, clear breakdown: money you deposited (remaining), money received, parent match remaining, interest credited (remaining).
- Show lifetime deposits, lifetime match awarded and lifetime interest earned, distinctly labeled so they are not mistaken for available funds. Display current APY and interest accrued but not yet credited separately.
- Savings-motivation card: "Every $1 you deposit earns $1 from the Bank of Mom and Dad" when the match is 100%. Show actual configured rate; zero means matching is off.
- Clear **Send money** primary button and **Activity** secondary button.
- No precision beyond cents on child-facing money; unsettled fractional interest is tracked internally.

### Transfer
1. Choose recipient from active siblings and "The House" (never yourself).
2. Enter amount, optional short memo (plain text, max 120 characters).
3. Review recipient, dollar amount, source breakdown if relevant, resulting available balance, and a plain-language warning that confirmed transfers cannot be self-canceled.
4. Confirm. On success, show receipt and updated balance, and insert it into activity for sender and recipient. On insufficient funds, explain and offer to change the amount. Never charge twice on double-tap or retry.
5. House example: pay $5 for a family purchase. This is a ledger payment to parents; no real external transfer occurs.

### Activity
Newest first, with date, type, signed amount and resulting available balance (if provided consistently). Label deposits, parent match, interest, sibling money received, sent money, House payment, parent withdrawal, correction. Deposit and match can group visually as one receipt with two distinct lines. Filter by transaction type and date. Empty account: show how to make a first real-world deposit with a parent.

## 4. Parent administration

Separate admin login and admin dashboard (no hidden button as the security boundary).

- Account overview: each child, status, available balance, deposits, parent match, interest posted/accrued, and household totals. Show amount parents owe all children (excluding House) plus House payments collected.
- **Record deposit:** choose child, enter amount of actual new money, memo/reference, preview match and resulting balance; verify external cash received outside app. One confirmation atomically records deposit and match. Receipt has an id and timestamp. Opening balances/imports are explicitly non-matchable; no bank sync.
- **Record withdrawal:** choose child, amount and memo; confirm only after personally giving cash or otherwise honoring the withdrawal outside app. Debits available funds, not pending interest; no match.
- **Record correction or reversal:** no balance overwrite; select the original transaction and provide required reason, preview effects, and submit a compensating posting. Never delete financial history. Admins can record clearly labeled non-matchable adjustments, including interest corrections when necessary.
- **Settings:** APY, parent-match percentage, optionally disable transfers for a specific child, and account administration. Show when a change takes effect. Default match 100%, APY 5.00% as a proposed starting rate for a demo; parents must set/confirm actual values in private deployment setup.
- **Account setup:** create any number of children with unique aliases and display names; set temporary passwords through an enrollment/reset flow. Disable transfers or account login without destroying history; reset password securely, invalidate sessions.
- **Statements and backup:** CSV of a selected account or whole household (admin-only); dates, transaction type, source/destination aliases, amounts and notes. Reconcile balances and ledger; support backup and tested restoration.

## 5. Business defaults (owner can adjust)

- Verified genuinely new outside cash recorded by parent is eligible for match, excluding already withdrawn funds; initial/imported balances, sibling transfers, payments, withdrawals, adjustments, interest, and matches themselves are not.
- Match is 100% by default. Apply the currently effective rate to each qualifying deposit, explicitly preview it. Record deposits and match as separate ledger lines. Parent match remains conditional forever: it is never spendable, and removing original deposited principal forfeits the corresponding per-deposit amount at its original rate. Credited interest and received money are spent before principal. Previously accrued interest is never forfeited. No time-based vesting.
- Interest accrues daily on total eligible posted balance plus unposted accrued interest (including parent match and received funds), credited monthly. See [ledger rules](LEDGER.md). Pending/unposted interest is not spendable.
- No overdrafts, fees, investment risk, automatic external payment, real-world bank links, or loans. Use House as an explicit ledger destination instead of pretending the app can pay merchants.
- Admin settings are prospective; the app must not silently change historical interest or match.
- MVP is for one private household; optional future multi-household support requires isolation by household from the start.

## 6. Visual direction

Warm, confident miniature bank: deep navy, cream, green for balance growth; accessible contrast and no ads, analytics or distracting UI. Large numbers, readable typography, friendly short labels, 44px minimum touch targets, visible keyboard focus, proper labels for money fields. Mobile view is primary: balance on top, breakdown, send button, activity. Admin view prioritizes quick accurate bookkeeping. Use no stock photos of children, public profiles, or actual family images.

Design should work at 320px viewport and desktop; support keyboard navigation, screen reader names, inline validation, empty, loading, offline-error and success states. Do not expose previous account data after logout or via cached pages.

## 7. Out of scope

Real bank integrations, tax reporting, actual retirement accounts or investment instruments, public registration, account-to-account messaging, public profiles, social rankings, external money movement, third-party analytics, payment rails and in-app financial advice. The app teaches saving; balances are informal family obligations, not bank deposits or insured funds.
