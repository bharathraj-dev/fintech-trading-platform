import { describe, expect, it } from "vitest";
import { validateKyc, validateProfile } from "../../lib/profile-validation";

const TODAY = new Date(2026, 10, 11); // 11 November 2026

describe("validateProfile", () => {
    it("accepts a display name and a mail-shaped address", () => {
        expect(validateProfile({ display_name: "Ada Lovelace", email: "ada@example.com" })).toEqual({});
    });

    it("requires an email instead of silently leaving the old one in place", () => {
        expect(validateProfile({ display_name: "", email: "   " })).toEqual({ email: "Email is required." });
    });

    it("rejects addresses without an @ and a dotted domain", () => {
        expect(validateProfile({ display_name: "", email: "not-an-email" }).email).toBe(
            "Enter a valid email address.",
        );
        expect(validateProfile({ display_name: "", email: "ada@example" }).email).toBe(
            "Enter a valid email address.",
        );
    });

    it("counts the trimmed display name against the server's 120-character limit", () => {
        expect(validateProfile({ display_name: "x".repeat(120), email: "ada@example.com" })).toEqual({});
        expect(validateProfile({ display_name: `  ${"x".repeat(121)}  `, email: "ada@example.com" }).display_name).toBe(
            "Display name must be 120 characters or fewer.",
        );
    });
});

describe("validateKyc", () => {
    const valid = {
        legal_name: "Ada Lovelace",
        date_of_birth: "1990-12-10",
        country: "gb",
        document_number: "P1234567",
    };

    it("accepts a complete application", () => {
        expect(validateKyc(valid, TODAY)).toEqual({});
    });

    it("reports every empty field at once", () => {
        expect(
            validateKyc(
                { legal_name: " ", date_of_birth: "", country: "", document_number: "" },
                TODAY,
            ),
        ).toEqual({
            legal_name: "Legal name must be at least 2 characters.",
            date_of_birth: "Date of birth is required.",
            country: "Enter a two-letter country code.",
            document_number: "Document number must be at least 4 characters.",
        });
    });

    it("rejects a date of birth in the future", () => {
        expect(
            validateKyc({ ...valid, date_of_birth: "2027-01-01" }, TODAY).date_of_birth,
        ).toBe("Date of birth must be in the past.");
    });

    it("rejects an applicant who is not yet 18", () => {
        expect(
            validateKyc({ ...valid, date_of_birth: "2008-11-12" }, TODAY).date_of_birth,
        ).toBe("You must be at least 18 years old to verify your identity.");
    });

    it("accepts an applicant on their eighteenth birthday", () => {
        expect(validateKyc({ ...valid, date_of_birth: "2008-11-11" }, TODAY).date_of_birth).toBeUndefined();
    });

    it("rejects an impossible calendar date", () => {
        expect(
            validateKyc({ ...valid, date_of_birth: "1990-02-31" }, TODAY).date_of_birth,
        ).toBe("Enter a valid date of birth.");
    });

    it("rejects a country that is not two letters", () => {
        expect(validateKyc({ ...valid, country: "USA" }, TODAY).country).toBe(
            "Enter a two-letter country code.",
        );
        expect(validateKyc({ ...valid, country: "1 " }, TODAY).country).toBe(
            "Enter a two-letter country code.",
        );
    });

    it("requires at least four characters in the document number", () => {
        expect(validateKyc({ ...valid, document_number: "P12" }, TODAY).document_number).toBe(
            "Document number must be at least 4 characters.",
        );
    });
});
