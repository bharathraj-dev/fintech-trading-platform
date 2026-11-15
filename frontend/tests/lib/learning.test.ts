import { describe, expect, it } from "vitest";
import { LESSONS, RESOURCES } from "../../lib/learning";

/**
 * The curriculum is data, and the Learn page plus the assistant both trust it.
 * These assertions pin the contract so a new lesson cannot ship with an empty
 * body, a duplicate id or a broken practice link.
 */
describe("learning curriculum", () => {
    it("ships enough lessons to be worth calling a curriculum", () => {
        expect(LESSONS.length).toBeGreaterThanOrEqual(6);
    });

    it("gives every lesson a unique id", () => {
        const ids = LESSONS.map((lesson) => lesson.id);
        expect(new Set(ids).size).toBe(ids.length);
    });

    it("gives every lesson content, takeaways and a positive duration", () => {
        for (const lesson of LESSONS) {
            expect(lesson.body.length, lesson.id).toBeGreaterThan(0);
            expect(lesson.takeaways.length, lesson.id).toBeGreaterThan(0);
            expect(lesson.minutes, lesson.id).toBeGreaterThan(0);
            expect(lesson.summary.trim().length, lesson.id).toBeGreaterThan(20);
        }
    });

    it("points practice links at in-app routes", () => {
        const withPractice = LESSONS.filter((lesson) => lesson.practice);
        expect(withPractice.length).toBeGreaterThan(0);
        for (const lesson of withPractice) {
            expect(lesson.practice!.href.startsWith("/"), lesson.id).toBe(true);
        }
    });

    it("keeps every external resource on https with a stated reason", () => {
        expect(RESOURCES.length).toBeGreaterThanOrEqual(8);
        for (const resource of RESOURCES) {
            expect(resource.href.startsWith("https://"), resource.href).toBe(true);
            expect(resource.why.trim().length, resource.href).toBeGreaterThan(20);
        }
    });

    it("labels every resource with a known kind and level", () => {
        const kinds = ["course", "reference", "video", "regulator"];
        const levels = ["beginner", "intermediate"];
        for (const resource of RESOURCES) {
            expect(kinds, resource.href).toContain(resource.kind);
            expect(levels, resource.href).toContain(resource.level);
        }
    });

    it("covers mechanics, cost and behaviour, not just definitions", () => {
        expect(LESSONS.length).toBeGreaterThanOrEqual(10);
        const ids = new Set(LESSONS.map((lesson) => lesson.id));
        for (const id of ["order-types", "costs-and-slippage", "why-retail-loses", "cash-locks", "trade-journal"]) {
            expect(ids.has(id), id).toBe(true);
        }
    });

    it("gives every lesson real prose rather than a stub", () => {
        for (const lesson of LESSONS) {
            for (const paragraph of lesson.body) {
                expect(paragraph.length, lesson.id).toBeGreaterThan(80);
            }
        }
    });

    it("curates enough video channels to be worth the section", () => {
        const videos = RESOURCES.filter((resource) => resource.kind === "video");
        expect(videos.length).toBeGreaterThanOrEqual(10);
        for (const video of videos) {
            expect(video.href.startsWith("https://www.youtube.com/@"), video.title).toBe(true);
        }
    });
});
