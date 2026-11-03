import Link from "next/link";

/// Served for an unmatched path. Next's default 404 is unstyled and offers no way back
/// into the console, which reads as a broken deployment rather than a wrong address.
export default function NotFound() {
  return (
    <main className="boundary">
      <p className="eyebrow">404</p>
      <h1>No such page</h1>
      <p className="muted">
        That address does not exist in this console. It may have been renamed, or the link may have been cut short by
        an email client.
      </p>
      <div className="stack">
        <Link className="button" href="/dashboard">
          Back to dashboard
        </Link>
        <Link className="button secondary" href="/markets">
          Go to markets
        </Link>
      </div>
    </main>
  );
}
