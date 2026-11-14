"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Loading } from "../../components/ui/Loading";
import { api } from "../../lib/api";
import type { NotificationItem } from "../../lib/types";

const REFRESH_MS = 60_000;

export default function NotificationsPage() {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (before?: string) => {
    const feed = await api.getNotifications({ limit: 30, before });
    setItems((current) => (before ? [...current, ...feed.notifications] : feed.notifications));
    setCursor(feed.next_before ?? null);
  }, []);

  useEffect(() => {
    let active = true;
    api
      .getNotifications({ limit: 30 })
      .then((feed) => {
        if (!active) return;
        setItems(feed.notifications);
        setCursor(feed.next_before ?? null);
        setLoadError(null);
      })
      .catch((cause) => {
        if (active) setLoadError(cause instanceof Error ? cause.message : "Could not load notifications");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    const timer = window.setInterval(() => {
      api
        .getNotifications({ limit: 30 })
        .then((feed) => {
          if (!active) return;
          setItems(feed.notifications);
          setCursor(feed.next_before ?? null);
          setLoadError(null);
        })
        .catch(() => undefined);
    }, REFRESH_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  async function retryInitial() {
    setLoading(true);
    setLoadError(null);
    try {
      await load();
    } catch (cause) {
      setLoadError(cause instanceof Error ? cause.message : "Could not load notifications");
    } finally {
      setLoading(false);
    }
  }

  async function older() {
    if (!cursor) return;
    setLoadingMore(true);
    setError(null);
    try {
      await load(cursor);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load older notifications");
    } finally {
      setLoadingMore(false);
    }
  }

  if (loading) {
    return (
      <AppShell>
        <Loading label="Loading notifications" />
      </AppShell>
    );
  }

  if (loadError) {
    return (
      <AppShell>
        <h1>Notifications</h1>
        <Card title="Notifications unavailable" eyebrow="Could not load">
          <p className="error" role="alert">
            {loadError}
          </p>
          <p className="muted">Nothing was changed. Try again, or sign out and back in.</p>
          <div className="form-row">
            <Button className="secondary" onClick={retryInitial}>
              Try again
            </Button>
          </div>
        </Card>
      </AppShell>
    );
  }

  return (
    <AppShell>
      <h1>Notifications</h1>
      <p className="muted">
        Order, funding and identity activity for this account. The feed is built from the same
        append-only audit rows that record each change, so a notification cannot exist for something
        the platform did not do.
      </p>

      {error && <p className="error">{error}</p>}

      <Card title="Recent activity" eyebrow={`${items.length} shown`}>
        {items.length === 0 ? (
          <p className="muted">Nothing yet. Orders, deposits and funding decisions appear here.</p>
        ) : (
          <ul className="stack">
            {items.map((item) => (
              <li key={item.id} className="form-row" style={{ justifyContent: "space-between" }}>
                <div>
                  <strong>{item.title}</strong>
                  <p className="muted">{item.message}</p>
                  <small className="muted">{item.event_type}</small>
                </div>
                <small className={item.result === "success" ? "muted" : "error"}>
                  {new Date(item.created_at).toLocaleString()}
                </small>
              </li>
            ))}
          </ul>
        )}
        {cursor && (
          <Button className="secondary" onClick={older} disabled={loadingMore}>
            {loadingMore ? "Loading..." : "Load older"}
          </Button>
        )}
      </Card>
    </AppShell>
  );
}
