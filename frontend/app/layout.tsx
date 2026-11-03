import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AnalyticsConsent } from "../components/AnalyticsConsent";
import "./globals.css";

export const metadata: Metadata = {
	title: "Northstar Simulated Markets",
	description: "Real-time simulated trading dashboard",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
	return (
		<html lang="en">
			<body>
				{children}
				<AnalyticsConsent />
			</body>
		</html>
	);
}
