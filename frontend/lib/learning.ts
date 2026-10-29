export type Lesson = {
    id: string;
    title: string;
    minutes: number;
    summary: string;
    body: string[];
    takeaways: string[];
    practice?: { label: string; href: string };
};

export type Resource = {
    title: string;
    publisher: string;
    kind: "course" | "reference" | "video" | "regulator";
    level: "beginner" | "intermediate";
    href: string;
    why: string;
};

/**
 * Beginner curriculum. Written to answer the three questions a new trader actually
 * has: what is this, where does profit come from, and what do I do first. Links are
 * curated to stable publishers and channel pages rather than individual videos,
 * which get taken down.
 */
export const LESSONS: Lesson[] = [
    {
        id: "what-is-a-market",
        title: "What a stock market actually is",
        minutes: 6,
        summary: "An exchange is a rulebook plus a matching engine. Everything else is plumbing.",
        body: [
            "A share is a unit of ownership in a company. The stock market is where those units change hands. It is not a building and it is not a source of money — it is a marketplace that lets a buyer and a seller agree on a price at the same moment.",
            "Four parties sit between you and that agreement: your broker (holds your account, sends your order), the exchange (matches orders and publishes prices), the clearing house (guarantees settlement so neither side can walk away), and the regulator (sets the rules and audits everyone).",
            "Prices move because the queue of buyers and sellers changes. New information — an earnings report, an interest-rate decision, a competitor's failure — changes what people are willing to pay, and the price moves to wherever the next trade clears.",
        ],
        takeaways: [
            "You never buy from 'the market'; you buy from a specific counterparty at a specific price.",
            "Your broker is an intermediary, not a counterparty — your shares are held in your name.",
            "Prices reflect expectations, not fairness. A cheap-looking price can stay cheap for years.",
        ],
    },
    {
        id: "how-a-price-forms",
        title: "How a price forms: the order book",
        minutes: 7,
        summary: "Bid, ask, spread, and why a market order can cost more than you expected.",
        body: [
            "Every instrument has two queues: bids (what buyers will pay) and asks (what sellers will accept). The best bid is the highest price someone will pay right now; the best ask is the lowest price someone will accept. The gap between them is the spread.",
            "A market order crosses the spread immediately and takes whatever is available — it can fill at several prices if the size is larger than the top level. A limit order joins the queue and waits, guaranteeing price but not execution.",
            "Your order only executes when it meets a counterparty. If you buy at 100.00 and nobody is selling at 100.00, you wait. This is why an order can sit in 'accepted' state for minutes or hours.",
        ],
        takeaways: [
            "Market order = certainty of execution, no certainty of price.",
            "Limit order = certainty of price, no certainty of execution.",
            "A wide spread is a real cost. Illiquid instruments eat returns quietly.",
        ],
        practice: { label: "Watch a live order book", href: "/markets" },
    },
    {
        id: "where-profit-comes-from",
        title: "Where profit actually comes from",
        minutes: 8,
        summary: "Capital gains, dividends, and the uncomfortable truth about active trading.",
        body: [
            "There are exactly three sources of return from owning a share: the price rises (capital gain), the company pays out cash (dividend), or you trade against someone else's mistake (speculative profit).",
            "The first two are the return of the business itself — earnings growth and cash distribution. Over long periods that is where most equity return comes from, and it is available to anyone who simply holds a diversified basket.",
            "The third is a zero-sum game before costs and a negative-sum game after them. Every trade has a winner and a loser, and both pay a spread and a fee. Consistently extracting money from other informed participants is a profession, not a side effect of enthusiasm.",
            "This is why the honest beginner answer to 'how do I make a profit?' is: own productive assets for a long time, keep costs low, and size positions so that being wrong does not end your participation.",
        ],
        takeaways: [
            "Long-run equity returns come from business earnings, not from clever timing.",
            "Trading is zero-sum before costs; after spread and fees it is negative-sum.",
            "Surviving drawdowns matters more than maximising good years.",
        ],
    },
    {
        id: "reading-a-chart",
        title: "Reading a price chart",
        minutes: 6,
        summary: "What a candle encodes, which timeframe to use, and what charts cannot tell you.",
        body: [
            "A candlestick compresses a period into four numbers: open, high, low, close. The body spans open to close; the wicks reach the extremes. One daily candle summarises a whole session of negotiation.",
            "Timeframe changes the story, not the data. A violent-looking 1-minute candle is noise inside a calm daily candle. Beginners lose money reading noise as signal.",
            "A chart shows what already happened. It carries no information about the future, and patterns are descriptive, not predictive. What a chart is genuinely good for is context: where price has been, how violently it moves, and how far it has fallen from its peak.",
        ],
        takeaways: [
            "Open, high, low, close — four numbers per period.",
            "Use daily or weekly bars to learn; intraday noise teaches the wrong lessons.",
            "The useful chart question is 'what has this done and how violently?', not 'what will it do next?'",
        ],
        practice: { label: "Open the 15-year archive", href: "/history" },
    },
    {
        id: "risk-and-sizing",
        title: "Risk, drawdown and position sizing",
        minutes: 7,
        summary: "The only part of trading you fully control.",
        body: [
            "Drawdown is the fall from a peak to the following trough. A 50% drawdown requires a 100% gain to recover, which is why the size of the fall matters more than the size of the rise.",
            "Position sizing is the decision of how much of your capital one idea may risk. A common professional starting point is 1–2% of capital per idea, so a run of losses is survivable and one good year does not define your outcome.",
            "Leverage multiplies both directions and adds a funding cost. It converts an uncomfortable drawdown into a forced exit at the worst possible moment, because margin calls do not wait for your thesis to be proven right.",
        ],
        takeaways: [
            "Losses and gains are asymmetric: -50% needs +100% to break even.",
            "Decide the maximum loss before you enter, not after.",
            "Leverage does not increase edge; it increases the consequence of being wrong.",
        ],
    },
    {
        id: "first-thirty-days",
        title: "Your first thirty days",
        minutes: 5,
        summary: "A concrete sequence that costs nothing and teaches the most.",
        body: [
            "Week 1 — learn the mechanics. Place a few limit orders on this platform's paper account. Cancel them. Watch the reserved cash move and come back. Mechanics become boring fast, which is the point.",
            "Week 2 — study one instrument. Open the 15-year archive, note its worst drawdown, and ask whether you could hold through that number without selling at the bottom.",
            "Week 3 — write a rule. One sentence covering entry, exit, and maximum loss. If you cannot state it before entering, you do not have a strategy, you have an impulse.",
            "Week 4 — review. Count your trades, your wins, your losses, and the cost of the spread. Most people discover their edge was smaller than their costs. That lesson is nearly free here and expensive in a live account.",
        ],
        takeaways: [
            "Practise mechanics on paper until they are automatic.",
            "Study the drawdown before the upside.",
            "Never trade without a written exit.",
        ],
        practice: { label: "Place a paper order", href: "/orders" },
    },
];

/** Curated, stable publishers. Channel and course pages rather than single videos. */
export const RESOURCES: Resource[] = [
    {
        title: "Introduction to Investing",
        publisher: "U.S. SEC — Investor.gov",
        kind: "regulator",
        level: "beginner",
        href: "https://www.investor.gov/introduction-investing",
        why: "The regulator's own plain-language primer. Free of sales pitches, and the correct baseline for how markets are supposed to work.",
    },
    {
        title: "Varsity — Stock Market Basics",
        publisher: "Zerodha Varsity",
        kind: "course",
        level: "beginner",
        href: "https://zerodha.com/varsity/module/introduction-to-stock-markets/",
        why: "The best free structured course available: order types, clearing, corporate actions, and risk, written for complete beginners.",
    },
    {
        title: "Core Finance: Stocks and Bonds",
        publisher: "Khan Academy",
        kind: "course",
        level: "beginner",
        href: "https://www.khanacademy.org/economics-finance-domain/core-finance/stock-and-bonds",
        why: "Short video lessons that explain what a share and a bond actually are, with the maths shown rather than asserted.",
    },
    {
        title: "Getting Started",
        publisher: "Bogleheads Wiki",
        kind: "reference",
        level: "beginner",
        href: "https://www.bogleheads.org/wiki/Getting_started",
        why: "The low-cost, long-horizon investing philosophy explained without products being sold. Useful counterweight to trading content.",
    },
    {
        title: "Investopedia — Investing Basics",
        publisher: "Investopedia",
        kind: "reference",
        level: "beginner",
        href: "https://www.investopedia.com/investing-101-4688182",
        why: "A dictionary-grade reference. Use it to look up a term, not to learn a strategy.",
    },
    {
        title: "Zerodha Varsity (video channel)",
        publisher: "YouTube",
        kind: "video",
        level: "beginner",
        href: "https://www.youtube.com/@ZerodhaVarsity",
        why: "The structured course in video form, with worked examples on order books and technical analysis.",
    },
    {
        title: "Ben Felix",
        publisher: "YouTube",
        kind: "video",
        level: "intermediate",
        href: "https://www.youtube.com/@BenFelixCSI",
        why: "Evidence-based analysis citing the underlying research. The antidote to trading-YouTube confidence.",
    },
    {
        title: "The Plain Bagel",
        publisher: "YouTube",
        kind: "video",
        level: "beginner",
        href: "https://www.youtube.com/@ThePlainBagel",
        why: "Calm, well-sourced explanations of market events and common mistakes, aimed at people starting out.",
    },
];
