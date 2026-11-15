import Link from "next/link";

/// The service worker serves this when a navigation fails and nothing is cached. It is
/// deliberately blunt: the dashboard is a live view, and a cached one would show stale
/// balances and prices as if they were current.
export default function Offline() {
	return (
		<main className="boundary">
			<p className="eyebrow">Offline</p>
			<h1>No connection</h1>
			<p className="muted">
				The app shell is installed, but the platform cannot reach the network. Balances, orders and
				prices are never cached: a stale figure would look like live data, which is worse than an
				error.
			</p>
			<p className="muted">Reconnect, then reload.</p>
			<div className="stack">
				<Link className="button" href="/dashboard">
					Try again
				</Link>
			</div>
		</main>
	);
}