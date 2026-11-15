import Link from "next/link";

import { supportEmail } from "../../lib/support";

export const metadata = {
  title: "Support — Northstar",
  description: "How to get help with your Northstar paper-trading account.",
};

/// Rendered per request so the operator can publish or change the support address
/// without rebuilding the image. Also the URL submitted to both app stores.
export const dynamic = "force-dynamic";

export default function SupportPage() {
  const email = supportEmail();

  return (
    <main className="legal">
      <p className="eyebrow">Northstar · paper trading simulator</p>
      <h1>Support</h1>
      <p className="muted">Last updated 14 November 2026</p>

      <p>
        Northstar is a <strong>paper-trading simulator</strong>. No real money is held, deposited or
        withdrawn. If something below does not answer your question, write to us and a person will
        read it.
      </p>

      <h2>Contact</h2>
      {email ? (
        <p>
          Email <a href={`mailto:${email}`}>{email}</a>. We aim to reply within two business days.
          Include the username on the account and, where relevant, the instrument and approximate
          time of the order so we can find it in the ledger.
        </p>
      ) : (
        <p>
          This deployment has not published a support address yet. The operator sets{" "}
          <code>SUPPORT_EMAIL</code> in the deployment environment; until then, use the operator
          contact details you were given when the account was created.
        </p>
      )}

      <h2>Common requests</h2>
      <ul>
        <li>
          <strong>Delete your account.</strong> Sign in and use Account → Delete account. Deletion is
          immediate; you do not need to ask support. See the <Link href="/privacy">privacy policy</Link>{" "}
          for exactly what is erased and what the append-only ledger retains.
        </li>
        <li>
          <strong>Reset your password.</strong> Use <Link href="/forgot-password">Forgot password</Link>.
          The reset link is valid for one hour and only the newest link works.
        </li>
        <li>
          <strong>Verify your email.</strong> Sign in and request a new verification message from the
          account page. If it does not arrive, check the spam folder before contacting support.
        </li>
        <li>
          <strong>Why can I not withdraw?</strong> There is nothing to withdraw. Balances are
          simulated credits issued by the operator, and deposits and withdrawals of real currency are
          not implemented by design.
        </li>
        <li>
          <strong>Report a bug or a wrong fill.</strong> Send the order ID, the instrument and what you
          expected. Orders, fills and balances can be checked against the double-entry ledger.
        </li>
      </ul>

      <h2>Security reports</h2>
      <p>
        If you believe you have found a vulnerability, contact the address above with enough detail to
        reproduce it. Please do not test against another person&apos;s account, run load tests against
        the public deployment, or publish the details before we have had a chance to respond.
      </p>

      <h2>What support cannot do</h2>
      <p>
        We cannot restore a deleted account, reverse a settled simulated trade, or turn simulated
        credits into real money. We also cannot give financial, investment, tax or legal advice.
      </p>

      <footer>
        <p className="muted">
          <Link href="/privacy">Privacy policy</Link> · <Link href="/terms">Terms of use</Link> ·{" "}
          <Link href="/login">Sign in</Link>
        </p>
      </footer>
    </main>
  );
}
