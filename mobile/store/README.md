# Store submission pack

Paste-ready values for the App Store and Play Console. The reasoning behind each answer —
and the policy clauses they follow from — lives in
[`docs/store-release.md`](../../docs/store-release.md); this file is the short version you
work from while filling in the forms.

Everything below assumes the framing that makes the app reviewable: **Northstar is a
paper-trading simulator, not a brokerage, and holds no real money.**

## Artwork in this folder

| File | Use | Spec |
|---|---|---|
| `icon-512.png` | Play Store listing icon | 512×512, no alpha |
| `feature-graphic.png` | Play Store feature graphic | 1024×500 |
| `screenshots/<platform>/` | App Store and Play phone screenshots | captured from a running build |

Regenerate the drawn artwork with `python3 scripts/generate-assets.py`. Screenshots are
**not** generated: `scripts/capture-screenshots.sh ios|android` captures them from a real
build with a populated demo account.

Launcher images used by Expo live one level up in `assets/`: `icon.png`
(1024×1024, iOS), `adaptive-icon.png` (Android foreground) and `splash.png`.

## Listing fields

| Field | Value |
|---|---|
| Name | Northstar |
| Subtitle (iOS, 30 chars) | Practise trading, simulated |
| Short description (Play, 80 chars) | Practise trading with simulated money. No deposits, no withdrawals. |
| Primary category | Finance |
| Secondary category | Education |
| Support URL | `https://<host>/support` |
| Privacy policy URL | `https://<host>/privacy` |
| Terms URL | `https://<host>/terms` |
| Marketing URL | optional — `https://<host>` |
| Age rating | 18+ |
| In-app purchases | none |

Keywords (iOS): `paper trading, simulator, practice, stocks, order book, portfolio,
education`. Do not use invest, earn, returns, income, profit or guaranteed.

### Description

> Northstar is a paper-trading simulator. You get simulated cash, place orders against a
> simulated order book, and watch a portfolio, wallet and double-entry ledger respond as if
> the market were real.
>
> **Nothing here is real money.** You cannot deposit or withdraw currency. Prices come from
> the platform's own simulator, optionally anchored to archived historical bars, and are not
> a live market feed. A simulated profit is not evidence of skill.
>
> - Market and limit orders with partial fills and cancellation
> - Live depth book and candles at 1m, 5m, 1h and 1D
> - Positions, realised and unrealised P&L, marked-to-market portfolio
> - An assistant that answers questions about your own simulated account
> - A beginner curriculum before you risk anything real
>
> Built for people who want to learn how trading works before trying it with money.

## App Privacy (iOS)

Answer from what the app stores, not from the marketing copy. Do not select "Data Not
Collected".

| Data type | Collected | Linked to identity | Tracking |
|---|---|---|---|
| Email address | yes | yes | no |
| Name (KYC, optional) | yes | yes | no |
| Other user content (display name, assistant questions) | yes | yes | no |
| User ID | yes | yes | no |
| Financial info — simulated balances and orders | yes | yes | no |
| Product interaction (session replay, opt-in) | with consent | yes | no |

Diagnostics: no third-party crash SDK is bundled. If you add one, declare it.

## Data safety (Play)

| Question | Answer |
|---|---|
| Collects or shares user data? | Yes |
| Encrypted in transit? | Yes |
| Users can request deletion? | Yes, in-app: Account → Delete account |
| Data types | Email, name, user IDs, financial info (simulated), app interactions (consent) |
| Shared with third parties | Email address with the mail provider, for delivery only |
| Used for advertising? | No |

Financial features declaration: simulated trading / educational product, **no real-money
transactions**. Say the money is simulated in the same answer; a mismatch between the
declaration and the listing is the usual cause of a post-publication takedown.

## Review notes

> Northstar is a paper-trading simulator. It holds no real money, cannot accept deposits,
> and is not a broker. The demo account below is pre-funded with simulated credits.
>
> Demo: `<email>` / `<password>`
> Deletion: Account tab → Delete account (password required).
> Privacy policy: in-app Account → Privacy policy, or `https://<host>/privacy`.

Create the demo account **on the production deployment**, fund it with simulated credits,
place one market order and leave one limit order resting so the Orders screen is not empty.
Rotate the password after the review.

## Before you upload

- [ ] Build with `EXPO_PUBLIC_API_URL=https://<host>`; a build without it points at a
      placeholder host and every reviewer action fails.
- [ ] `/support` publishes a monitored address (`SUPPORT_EMAIL` set in the deployment).
- [ ] Transactional email works: register a fresh account and receive the verification mail.
- [ ] Error tracking is configured (`ERROR_REPORT_URL`) so a crash in review is visible.
- [ ] Screenshots show a visible simulated-money qualifier and match the shipped build.
- [ ] Both required iOS screenshot sizes and at least two Android screenshots are uploaded.
- [ ] Demo account credentials in the review notes are current.
