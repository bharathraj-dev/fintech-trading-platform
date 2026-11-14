"use client";

import { useEffect } from "react";
import { registerServiceWorker } from "../lib/pwa";

/// Mounted once in the root layout. Registration is production-only: in development
/// the dev server serves unhashed chunks under the same paths, and a cache-first
/// service worker would keep serving yesterday's module after an edit.
export function ServiceWorkerRegister() {
	useEffect(() => {
		if (process.env.NODE_ENV !== "production") return;
		void registerServiceWorker();
	}, []);

	return null;
}