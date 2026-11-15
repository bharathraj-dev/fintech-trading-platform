"use client";

import { useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { LESSONS, RESOURCES } from "../../lib/learning";

const KIND_LABEL: Record<string, string> = {
    course: "Course",
    reference: "Reference",
    video: "Video",
    regulator: "Regulator",
};

export default function LearnPage() {
    const [open, setOpen] = useState<string | null>(LESSONS[0]?.id ?? null);
    const totalMinutes = LESSONS.reduce((sum, lesson) => sum + lesson.minutes, 0);

    return (
        <AppShell>
            <header className="topbar">
                <div>
                    <div className="eyebrow">Start here</div>
                    <h1>Learn the market</h1>
                    <p className="muted">
                        {LESSONS.length} lessons · about {totalMinutes} minutes · written for someone who has never placed an
                        order.
                    </p>
                </div>
            </header>

            <Card title="A note before you begin">
                <p className="muted">
                    This platform trades <strong>simulated money</strong> against simulated and archived market data.
                    Nothing here can make or lose you real currency, which makes it the correct place to be wrong
                    while you learn. The fastest way to lose money in a real account is to practise with it.
                </p>
            </Card>

            <div style={{ marginTop: 16 }}>
                <Card title="Stuck? Ask the assistant">
                    <p className="muted">
                        The assistant reads your actual paper account, and it has written procedures for the things that
                        commonly go wrong rather than improvising an answer. Questions it handles:
                    </p>
                    <ul className="lesson-list">
                        <li>My order is not filling — what do I check?</li>
                        <li>I did not receive the verification email</li>
                        <li>Why is my cash locked, and how do I get it back?</li>
                        <li>How do I reset my password or delete my account?</li>
                    </ul>
                    <a className="button secondary" href="/assistant">
                        Open the assistant →
                    </a>
                </Card>
            </div>

            <div style={{ marginTop: 16 }} className="stack">
                {LESSONS.map((lesson, index) => {
                    const expanded = open === lesson.id;
                    return (
                        <Card key={lesson.id}>
                            <button
                                className="lesson-toggle"
                                type="button"
                                onClick={() => setOpen(expanded ? null : lesson.id)}
                                aria-expanded={expanded}
                            >
                                <span className="lesson-index">{String(index + 1).padStart(2, "0")}</span>
                                <span className="lesson-heading">
                                    <strong>{lesson.title}</strong>
                                    <span className="muted">{lesson.summary}</span>
                                </span>
                                <span className="lesson-meta muted">{lesson.minutes} min</span>
                            </button>

                            {expanded && (
                                <div className="lesson-body">
                                    {lesson.body.map((paragraph) => (
                                        <p key={paragraph.slice(0, 40)}>{paragraph}</p>
                                    ))}
                                    <h4>Takeaways</h4>
                                    <ul className="lesson-list">
                                        {lesson.takeaways.map((takeaway) => (
                                            <li key={takeaway}>{takeaway}</li>
                                        ))}
                                    </ul>
                                    {lesson.practice && (
                                        <a className="button secondary" href={lesson.practice.href}>
                                            {lesson.practice.label} →
                                        </a>
                                    )}
                                </div>
                            )}
                        </Card>
                    );
                })}
            </div>

            <div style={{ marginTop: 24 }}>
                <Card title="Curated external resources">
                    <p className="muted" style={{ marginBottom: 14 }}>
                        Links open in a new tab. I chose stable course and channel pages over individual videos,
                        because single videos get deleted and leave dead links behind.
                    </p>
                    <div className="resource-grid">
                        {RESOURCES.map((resource) => (
                            <a
                                key={resource.href}
                                className="resource"
                                href={resource.href}
                                target="_blank"
                                rel="noopener noreferrer"
                            >
                                <span className="resource-kind">
                                    {KIND_LABEL[resource.kind]} · {resource.level}
                                </span>
                                <strong>{resource.title}</strong>
                                <span className="muted">{resource.publisher}</span>
                                <span className="resource-why">{resource.why}</span>
                            </a>
                        ))}
                    </div>
                </Card>
            </div>
        </AppShell>
    );
}
