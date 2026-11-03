"use client";

import posthog from "posthog-js";

/// Session replay is a separate decision from signing in: the console works either way,
/// and nothing leaves the browser until the reader grants consent. The choice is kept in
/// localStorage because PostHog itself is not allowed to write its own identifiers before
/// that grant.
const CONSENT_KEY = "northstar_analytics_consent";

export type AnalyticsConsent = "granted" | "denied";

const projectKey = process.env.NEXT_PUBLIC_POSTHOG_KEY?.trim();
const apiHost = process.env.NEXT_PUBLIC_POSTHOG_HOST?.trim() || "https://us.i.posthog.com";

let started = false;

/// Reset and verification links carry their action token in the query string, and the
/// console's own API puts the address there too. Both the recorded request and the
/// pageview would otherwise send them to PostHog, so one redaction covers both.
const SECRET_QUERY = /([?&](token|access_token|refresh_token|email)=)[^&]+/gi;

function redactUrl(value: string): string {
  return value.replace(SECRET_QUERY, "$1[redacted]");
}

/// The banner is pointless without a project key, so the UI asks only when replay is
/// actually configured for this build.
export function analyticsConfigured(): boolean {
  return Boolean(projectKey);
}

export function getAnalyticsConsent(): AnalyticsConsent | undefined {
  if (typeof window === "undefined") return undefined;
  const stored = window.localStorage.getItem(CONSENT_KEY);
  return stored === "granted" || stored === "denied" ? stored : undefined;
}

/// Initialisation happens here and nowhere else, so every entry point (banner, a returning
/// reader, a consent change) goes through the same gate.
export function initAnalytics(): void {
  if (typeof window === "undefined" || started || !projectKey) return;
  if (getAnalyticsConsent() !== "granted") return;

  posthog.init(projectKey, {
    api_host: apiHost,
    capture_pageview: "history_change",
    // Anonymous visitors are not turned into person profiles; replay still records the
    // session, and an identified user can be linked later without a profile per visitor.
    person_profiles: "identified_only",
    // Everything a reader types is masked, including the trading forms. Password and email
    // inputs are masked by the SDK's own defaults as well, but a blanket rule cannot be
    // forgotten when a form grows a new field.
    session_recording: {
      maskAllInputs: true,
      // Replay records request URLs, and an auth callback can carry its token in the query
      // string. Values are redacted in the browser, so they never reach PostHog.
      maskCapturedNetworkRequestFn: (request) => {
        if (request.name) request.name = redactUrl(request.name);
        return request;
      },
    },
    // Automatic pageviews keep the full URL, which on /reset-password or /verify-email
    // includes the action token. Scrub it before the event is queued.
    before_send: (event) => {
      const properties = event?.properties;
      if (properties) {
        if (typeof properties.$current_url === "string") properties.$current_url = redactUrl(properties.$current_url);
        if (typeof properties.$referrer === "string") properties.$referrer = redactUrl(properties.$referrer);
      }
      return event;
    },
  });

  started = true;
}

export function setAnalyticsConsent(consent: AnalyticsConsent): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(CONSENT_KEY, consent);

  if (consent === "granted") {
    // A reader who declined earlier and changed their mind is already initialised, so the
    // instance only needs to be switched back on.
    if (started) posthog.opt_in_capturing();
    else initAnalytics();
    return;
  }

  // Withdrawing consent stops capture and drops the identifiers replay already stored.
  if (started) {
    posthog.opt_out_capturing();
    posthog.reset();
  }
}

/// Journey events are captured only after the consent gate opened. Callers pass no user
/// identifiers: the event name and the page it happened on are what link a replay to the
/// journey, and those are not personal data.
export function trackEvent(event: string, properties?: Record<string, string | number | boolean>): void {
  if (!started) return;
  posthog.capture(event, properties);
}
