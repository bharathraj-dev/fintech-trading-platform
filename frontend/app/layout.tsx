import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { AnalyticsConsent } from "../components/AnalyticsConsent";
import { ServiceWorkerRegister } from "../components/ServiceWorkerRegister";
import "./globals.css";

export const metadata: Metadata = {
	title: "Northstar Simulated Markets",
	description: "Real-time simulated trading dashboard",
	applicationName: "Northstar",
	manifest: "/manifest.webmanifest",
	appleWebApp: { capable: true, title: "Northstar", statusBarStyle: "default" },
	icons: {
		icon: [{ url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }],
		apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180" }],
	},
	formatDetection: { telephone: false },
};

export const viewport: Viewport = {
	width: "device-width",
	initialScale: 1,
	themeColor: "#f4f6f1",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
	return (
		<html lang="en">
			<body>
				{children}
				<AnalyticsConsent />
				<ServiceWorkerRegister />
			</body>
		</html>
	);
}
