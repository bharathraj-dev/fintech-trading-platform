# Store release pack

Everything needed to submit **Northstar** to the Apple App Store and Google Play, and nothing that
is not. Store policies change; treat the wording below as the answers to prepare, and re-read the
current guidance for financial apps before you submit.

The single most important framing decision: **this is a paper-trading simulator, not a brokerage.**
Every answer below follows from that. A listing that looks like a trading app but holds no money is
reviewable; one that is ambiguous about it is not.

---

## 1. What is being submitted

| Field | Value |
|---|---|
| Product name | Northstar |
| Subtitle / short description | Practise trading with simulated money |
| Primary category | Finance (secondary: Education) |
| Age rating | 18+ (accounts are 18+, enforced in the KYC submission path) |
| Contains real-money transactions | No |
| Requires an account | Yes — which makes in-app account deletion mandatory |
| Holds or transfers real money | No |

### Listing description (draft)

> Northstar is a paper-trading simulator. You get simulated cash, place orders against a simulated
> order book, and watch a portfolio, wallet and double-entry ledger respond as if the market were
> real.
>
> **Nothing here is real money.** You cannot deposit or withdraw currency. Prices come from the
> platform's own simulator, optionally anchored to archived historical bars, and are not a live
> market feed. A simulated profit is not evidence of skill.
>
> What you can do:
> - Place market and limit orders with a real order lifecycle: partial fills, amendment, cancellation
> - Watch a live depth book and candlestick charts at 1m, 5m, 1h and 1D
> - Track positions, realised and unrealised P&L, and a marked-to-market portfolio
> - Ask the assistant what happened in your own account, answered from your own figures
> - Work through a beginner curriculum before you risk anything real
>
> Built for people who want to learn how trading actually works before they try it with money.

Keywords to avoid: "invest", "earn", "returns", "passive income", "guaranteed", any promise of
profit. They are the fastest route to a rejection under accurate-metadata rules.

---

## 2. Required URLs

| Purpose | Path in this app | Status |
|---|---|---|
| Privacy policy | `/privacy` | Built — review the content against your deployment |
| Terms of use | `/terms` | Built |
| Support / contact | — | **Missing.** Needs a monitored address and a support URL |
| Marketing URL | — | Optional |

Both document pages are served outside the signed-in shell on purpose: a reviewer must be able to
read them without an account.

---

## 3. Apple App Store

### App Privacy ("nutrition label")

Answer from what the code actually stores, not from the marketing copy.

| Data type | Collected | Linked to identity | Used for tracking | Notes |
|---|---|---|---|---|
| Email address | Yes | Yes | No | Account, verification and reset mail |
| Name | Yes, if KYC submitted | Yes | No | Legal name is optional until the trading gate is on |
| Other user content | Yes | Yes | No | Display name; assistant questions |
| Identifiers — user ID | Yes | Yes | No | Internal UUID |
| Financial info | Yes — **simulated only** | Yes | No | Simulated balances, orders, fills, ledger |
| Usage data / product interaction | Only with consent | Yes | No | Masked session replay, opt-in |
| Diagnostics | No third-party crash SDK configured | — | — | See the error-tracking note in §6 |

Do not declare "Data Not Collected". It is not true, and it is the one answer that turns a routine
review into a rejection.

### Guidelines that apply

- **Account deletion (5.1.1(v)).** Apps that let someone create an account must let them delete it
  in-app. Implemented: Account → Delete account, with password re-entry.
- **Accurate metadata (2.3.1).** The listing, the screenshots and the in-app onboarding must all say
  the money is simulated. Screenshots that look like a real brokerage with real balances are the
  easiest way to lose a review cycle.
- **Data collection and storage (5.1.1).** The privacy policy must be reachable from inside the app
  and must match the privacy answers above.
- **Financial services.** Confirm the current requirement for who may submit a finance-category app.
  A clearly-labelled simulator avoids the licensing question entirely; a listing that implies real
  trading invites it.

### App Review notes

Paste this into the review-notes field — reviewers reject apps they cannot get past the login on:

> Northstar is a paper-trading simulator. It holds no real money, cannot accept deposits, and is
> not a broker. The demo account below is pre-funded with simulated credits.
> Demo: `<email>` / `<password>`
> Deletion: Account tab → Delete account (password required).

---

## 4. Google Play

### Data safety form

| Question | Answer |
|---|---|
| Does your app collect or share user data? | Yes |
| Is all collected data encrypted in transit? | Yes — the edge serves TLS only |
| Can users request data deletion? | Yes — in-app, Account → Delete account |
| Data types collected | Email, name, user IDs, financial info (simulated), app interactions (with consent) |
| Shared with third parties | Email address with the mail provider, for delivery only |
| Data used for advertising | No |

Play additionally requires a **financial features declaration**. Declare the app as a simulated
trading / educational product with no real-money transactions. Do not tick "app contains financial
features" without saying the money is simulated — that mismatch is the commonest cause of a
takedown after publication.

### Content rating

Complete the questionnaire as a finance/education app with **no** real-money gambling, no simulated
gambling with purchasable currency, and no user-generated content sharing. Returns 18+ or Mature.

---

## 5. Assets

| Asset | Spec | Status |
|---|---|---|
| App icon | 1024×1024, no transparency, no rounded corners | **Built** — `mobile/assets/icon.png`, from `npm run assets` |
| Store icon | 512×512 (Play) | **Built** — `mobile/store/icon-512.png` |
| Feature graphic | 1024×500 (Play) | **Built** — `mobile/store/feature-graphic.png` |
| Phone screenshots | 6.7" and 6.1" (iPhone), 1080×1920+ (Android) | **Missing** |
| Tablet screenshots | Optional on Play, required if you claim tablet support | **Missing** |
| Promo video | Optional | Not planned |

The artwork is generated, not hand-drawn: `cd mobile && npm run assets` rewrites every icon and
the feature graphic from one place. Regenerate after any brand change rather than editing a PNG.

Screenshots cannot be generated by a script that also has to be honest: they have to come from
a real build with real (simulated) data, or the reviewer's first comparison in §7 fails. Capture
them from `npx expo start` against a deployed edge, five frames:

markets with a chart → order ticket with the "simulated" label visible → portfolio with P&L →
orders with a partial fill → assistant.

Do not put a balance figure on a screenshot without a visible "simulated" qualifier.

---

## 6. Blocking work before submission

| # | Item | Why it blocks |
|---|---|---|
| 1 | **A build pointed at a real deployment** | `EXPO_PUBLIC_API_URL` is inlined at build time. A build made without it signs in against a placeholder host, so every reviewer action fails. Build with `EXPO_PUBLIC_API_URL=https://<your-host>` |
| 2 | Phone and tablet screenshots | Both stores reject on missing assets; icon, store icon and feature graphic are generated and committed |
| 3 | Support URL and monitored contact | Required field on both stores; the policy currently names `privacy@northstar.example`, a placeholder |
| 4 | Transactional email in production | A signup that cannot verify its address cannot complete |
| 5 | Error tracking | Without it a crash in review is invisible until they reject you |

### Builds

`mobile/eas.json` carries the three profiles. `eas init` writes the project id into
`mobile/app.json`; until that is done no build can be submitted.

```bash
cd mobile
npm ci
eas init                                        # once, writes extra.eas.projectId
eas build -p android --profile preview          # internal APK for a device test
eas build -p all --profile production           # .aab for Play, .ipa for the App Store
eas submit -p android --profile production      # upload the .aab
```

`production` increments the Android `versionCode` and the iOS build number from `app.json`,
so a re-submit cannot collide with the build a reviewer already tested.

A submission needs a Play Console account ($25 once) and, for iOS, an Apple Developer Program
account ($99/year). The builds themselves are free.

---

## 7. What a reviewer will actually try

1. Create an account. If the verification mail never arrives, they stop here.
2. Try to deposit real money. If they can, the app is no longer a simulator and needs a licence.
3. Look for a way to delete the account.
4. Read the privacy policy from inside the app.
5. Compare the screenshots to the running build.

Each of those is a row in §2, §3 or §6 above, which is why they are the blocking list rather than a
nice-to-have list.
