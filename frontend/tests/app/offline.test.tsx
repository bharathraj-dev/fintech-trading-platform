import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import Offline from "../../app/offline/page";

/// The service worker serves this page when a navigation fails, so it has to stand on its
/// own: no session, no data, and no claim that anything is still live.
describe("Offline page", () => {
	it("explains that nothing is cached and offers a way back", () => {
		render(<Offline />);

		expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("No connection");
		expect(screen.getByText(/never cached/i)).toBeInTheDocument();
		expect(screen.getByRole("link", { name: "Try again" })).toHaveAttribute("href", "/dashboard");
	});
});