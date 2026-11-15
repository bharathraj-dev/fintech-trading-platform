import Link from "next/link";

export const metadata = {
  title: "Privacy policy — Northstar",
  description: "What the Northstar paper-trading simulator stores, why, and how to remove it.",
};

/// Server component on purpose: a policy has to render for someone who is signed out,
/// including a store reviewer, and it must not depend on a session being present.
export default function PrivacyPolicyPage() {
  return (
    <main className="legal">
      <p className="eyebrow">Northstar · paper trading simulator</p>
      <h1>Privacy policy</h1>
      <p className="muted">Last updated 3 November 2026</p>

      <p>
        Northstar is a <strong>paper-trading simulator</strong>. It records trades against simulated market data.
        No real currency, securities or other financial asset is deposited, held, transferred or at risk here, and
        Northstar is not a broker, dealer, exchange, custodian or investment adviser.
      </p>

      <h2>What we store</h2>
      <ul>
        <li>
          <strong>Account details</strong> — your username, email address and display name. Your password is stored
          only as a slow hash; the password itself is never written down and cannot be recovered from what we keep.
        </li>
        <li>
          <strong>Optional identity verification</strong> — if you submit it, your legal name, date of birth, country,
          document type and document number. The console only ever displays the last four characters of a document
          number. Submitting it is optional unless the operator turns on the trading requirement.
        </li>
        <li>
          <strong>Simulated trading activity</strong> — orders, fills, positions, simulated balances and the
          double-entry ledger entries behind them.
        </li>
        <li>
          <strong>Sign-in security records</strong> — the sessions you have opened and when they were issued or
          revoked. Password-reset and email-verification links are stored only as digests, one link valid at a time,
          and they expire on their own.
        </li>
        <li>
          <strong>An audit log</strong> of actions taken on the platform. This log is append-only by design: entries
          cannot be edited or deleted, which is what makes it trustworthy.
        </li>
      </ul>

      <h2>Who else sees it</h2>
      <p>
        Each of these is only used where the operator of this deployment has configured it. None of them is required
        to use the simulator.
      </p>
      <ul>
        <li>
          <strong>An email provider</strong> receives your address and the content of verification and password-reset
          messages so that those links can reach you.
        </li>
        <li>
          <strong>An AI model provider</strong>, if the assistant is enabled, receives the question you type and the
          account and market figures needed to answer it. Do not type personal information into the assistant.
        </li>
        <li>
          <strong>Product analytics, only if you allow it</strong> — when you accept the session-replay prompt, masked
          recordings of console interactions are collected to find confusing screens. Form inputs are masked, and
          reset and verification links are redacted from recorded addresses. If you decline, nothing is sent.
        </li>
        <li>
          <strong>The operator&apos;s own monitoring</strong> — aggregate request counts and timings from the services.
        </li>
      </ul>
      <p>We do not sell your personal data, and we do not use it to advertise to you.</p>

      <h2>How long it is kept</h2>
      <p>
        Account details are kept until you delete the account. Session records lapse with their refresh token, at most
        30 days after they were last used. Reset links expire within an hour and verification links within a day.
      </p>
      <p>
        Deleting your account erases your display name, username and email address, deletes your password and signs
        you out everywhere, immediately. Simulated balances and ledger entries are kept, because the ledger is
        append-only and reversing settled entries would break the arithmetic that makes it an honest record. What
        survives is an opaque identifier; nothing in it names you or can be traced back to you.
      </p>

      <h2>Your choices</h2>
      <ul>
        <li>
          <strong>Delete your account</strong> at any time from the <Link href="/account">account page</Link>. This is
          the same switch the app stores require to exist inside the app, not a support request.
        </li>
        <li>
          <strong>Change your email address</strong> from the same page. Changing it clears its verified status, since
          a new address has not been proven yet.
        </li>
        <li>
          <strong>Withdraw analytics consent</strong> by clearing this site&apos;s data in your browser; recording
          stops and no further recordings are made.
        </li>
      </ul>
      <p>
        For any other request about your data, use the contact details on the{" "}
        <Link href="/support">support page</Link>. The address there is the one the operator monitors.
      </p>

      <h2>Children</h2>
      <p>Northstar is for people aged 18 and over. Accounts are not knowingly created for anyone younger.</p>

      <h2>Changes</h2>
      <p>
        If this policy changes materially, the date at the top changes and signed-in users are told in the console.
      </p>

      <footer>
        <p className="muted">
          <Link href="/terms">Terms of use</Link> · <Link href="/login">Sign in</Link>
        </p>
      </footer>
    </main>
  );
}
