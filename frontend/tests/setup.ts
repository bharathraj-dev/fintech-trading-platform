// Loads the jest-dom matchers (toHaveClass, toBeInTheDocument, ...) into Vitest's
// expect. Without `globals: true` the DOM is also not cleaned up between tests,
// so unmount explicitly.
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => {
    cleanup();
});
