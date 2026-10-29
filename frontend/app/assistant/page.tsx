"use client";

import { useEffect, useRef, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Card } from "../../components/ui/Card";
import { api } from "../../lib/api";

type Message = { role: "user" | "assistant"; text: string; provider?: string; tools?: string[] };

const OPENERS = [
    "What is my balance?",
    "Show my recent orders",
    "How has AAPL performed over 15 years?",
    "How do I make a profit?",
    "How should I size a position?",
    "What should I learn first?",
];

/** Minimal markdown: bold spans, dash bullets, and line breaks. Avoids a renderer. */
function render(text: string) {
    return text.split("\n").map((line, index) => {
        // Answers are mostly bullet lists, so a raw "- " prefix reads as noise.
        const isBullet = /^[-*]\s+/.test(line);
        const body = isBullet ? line.replace(/^[-*]\s+/, "") : line;
        if (body.trim() === "") return <div key={index} className="chat-gap" />;
        const parts = body.split(/(\*\*[^*]+\*\*)/g).filter(Boolean);
        const content = parts.map((part, partIndex) =>
            part.startsWith("**") && part.endsWith("**") ? (
                <strong key={partIndex}>{part.slice(2, -2)}</strong>
            ) : (
                <span key={partIndex}>{part}</span>
            )
        );
        return (
            <p key={index} className={isBullet ? "chat-bullet" : undefined}>
                {content}
            </p>
        );
    });
}

export default function AssistantPage() {
    const [messages, setMessages] = useState<Message[]>([]);
    const [input, setInput] = useState("");
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const endRef = useRef<HTMLDivElement | null>(null);

    useEffect(() => {
        endRef.current?.scrollIntoView({ behavior: "smooth" });
    }, [messages, busy]);

    async function send(question: string) {
        const trimmed = question.trim();
        if (!trimmed || busy) return;
        setError(null);
        setInput("");
        setMessages((previous) => [...previous, { role: "user", text: trimmed }]);
        setBusy(true);
        try {
            const reply = await api.chatAgent(trimmed);
            setMessages((previous) => [
                ...previous,
                { role: "assistant", text: reply.answer, provider: reply.provider, tools: reply.tools },
            ]);
        } catch {
            setError("The assistant could not be reached. Check that agent-service is running, then try again.");
        } finally {
            setBusy(false);
        }
    }

    return (
        <AppShell>
            <header className="topbar">
                <div>
                    <div className="eyebrow">Platform assistant</div>
                    <h1>Ask Northstar</h1>
                    <p className="muted">
                        Answers come from your own paper account and the archived market data. It is scoped to this
                        platform and will say so when a question is out of scope.
                    </p>
                </div>
            </header>

            <Card title="Conversation">
                {messages.length === 0 && (
                    <div className="assistant-empty">
                        <p className="muted">Try one of these to start:</p>
                        <div className="chip-row">
                            {OPENERS.map((opener) => (
                                <button key={opener} className="chip" type="button" onClick={() => send(opener)}>
                                    {opener}
                                </button>
                            ))}
                        </div>
                    </div>
                )}

                <div className="chat-log">
                    {messages.map((message, index) => (
                        <div key={index} className={`chat-bubble ${message.role}`}>
                            <div className="chat-text">{render(message.text)}</div>
                            {message.role === "assistant" && (
                                <div className="chat-meta muted">
                                    {message.provider === "local-engine"
                                        ? "local engine · no model configured"
                                        : message.provider}
                                    {message.tools && message.tools.length > 0
                                        ? ` · ${message.tools.join(", ")}`
                                        : ""}
                                </div>
                            )}
                        </div>
                    ))}
                    {busy && (
                        <div className="chat-bubble assistant">
                            <div className="chat-text muted">Thinking…</div>
                        </div>
                    )}
                    <div ref={endRef} />
                </div>

                {error && (
                    <p className="error" role="alert">
                        {error}
                    </p>
                )}

                <form
                    className="chat-form"
                    onSubmit={(event) => {
                        event.preventDefault();
                        send(input);
                    }}
                >
                    <input
                        value={input}
                        onChange={(event) => setInput(event.target.value)}
                        placeholder="Ask about your account, an instrument, or how the market works…"
                        aria-label="Message"
                        maxLength={2000}
                    />
                    <button className="button" type="submit" disabled={busy || input.trim().length === 0}>
                        Send
                    </button>
                </form>
            </Card>
        </AppShell>
    );
}
