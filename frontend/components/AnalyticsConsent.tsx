"use client";

import { useEffect, useState } from "react";
import { analyticsConfigured, getAnalyticsConsent, initAnalytics, setAnalyticsConsent } from "../lib/analytics";

/// Mounted once in the root layout. Recording never starts on its own: a returning reader
/// with a stored grant is initialised here, an undecided reader is asked, and a reader who
/// declined is left alone.
export function AnalyticsConsent() {
    const [asking, setAsking] = useState(false);

    useEffect(() => {
        if (!analyticsConfigured()) return;
        const consent = getAnalyticsConsent();
        if (consent === "granted") {
            initAnalytics();
            return;
        }
        setAsking(consent === undefined);
    }, []);

    if (!asking) return null;

    function decide(consent: "granted" | "denied") {
        setAnalyticsConsent(consent);
        setAsking(false);
    }

    return (
        <aside className="consent-banner" role="dialog" aria-label="Session replay consent">
            <div>
                <div className="eyebrow">Session replay</div>
                <p className="muted">
                    Allow masked session recordings so we can see where the simulator trips people up. Form
                    inputs are always masked, and nothing is recorded unless you allow it.
                </p>
            </div>
            <div className="consent-actions">
                <button className="button" onClick={() => decide("granted")}>
                    Allow recordings
                </button>
                <button className="button secondary" onClick={() => decide("denied")}>
                    No thanks
                </button>
            </div>
        </aside>
    );
}
