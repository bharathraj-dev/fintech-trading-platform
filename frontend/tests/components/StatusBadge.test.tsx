import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { StatusBadge } from "../../components/ui/StatusBadge";

/**
 * StatusBadge is the single place a trading state becomes a colour, so its
 * mapping is behaviour worth pinning: a mis-signed REJECTED or FILLED is a
 * misleading UI rather than a cosmetic bug.
 */
describe("StatusBadge", () => {
    it.each(["OPEN", "FILLED", "CONNECTED", "APPROVED", "ACTIVE"])("marks %s as good", (value) => {
        render(<StatusBadge value={value} />);

        expect(screen.getByText(value)).toHaveClass("badge", "good");
    });

    it.each(["ERROR", "REJECTED", "CANCELLED", "CLOSED", "WARNING", "DEGRADED", "DISCONNECTED", "UNAVAILABLE"])(
        "marks %s as bad",
        (value) => {
            render(<StatusBadge value={value} />);

            expect(screen.getByText(value)).toHaveClass("badge", "bad");
        }
    );

    it("leaves unknown states uncoloured", () => {
        render(<StatusBadge value="PENDING_REVIEW" />);

        const badge = screen.getByText("PENDING_REVIEW");
        expect(badge).toHaveClass("badge");
        expect(badge).not.toHaveClass("good");
        expect(badge).not.toHaveClass("bad");
    });

    it("treats live engine lifecycle states as good", () => {
        render(<StatusBadge value="partially_filled" />);

        expect(screen.getByText("partially_filled")).toHaveClass("badge", "good");
    });

    it("preserves the original casing in the label", () => {
        render(<StatusBadge value="rejected" />);

        expect(screen.getByText("rejected")).toHaveClass("bad");
    });
});
