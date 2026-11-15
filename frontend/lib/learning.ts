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
        id: "order-types",
        title: "Order types and time in force",
        minutes: 6,
        summary: "Market, limit and stop — and the fourth decision nobody mentions.",
        body: [
            "An order is an instruction with three parts: what to trade, which side, and how you are willing to have it executed. The first two are obvious; the third is where most of the cost and the confusion lives.",
            "A market order says 'fill now at whatever is available'. It removes the price question entirely and hands you the spread as a cost. A limit order says 'fill at this price or better, otherwise wait' — it removes the timing question and hands you the risk of not trading.",
            "A stop order sits dormant until the market trades through a trigger price, then becomes a market order. That is a reasonable exit and a poor entry: once the trigger fires you have no price control, and in a fast fall the fill can be far from the trigger.",
            "Time in force decides how long the instruction lives. Good till cancelled rests until you cancel it, day dies at the close, immediate-or-cancel takes what it can now and drops the rest, and fill-or-kill completes in full or not at all. A resting order holds cash until it resolves, which is the subject of a later lesson.",
        ],
        takeaways: [
            "Market order: price unknown, execution certain.",
            "Limit order: price certain, execution uncertain.",
            "A stop order becomes a market order when it triggers — it does not cap your loss.",
            "Time in force is a decision about how long you want exposure, not a detail.",
        ],
        practice: { label: "Place a paper limit order", href: "/orders" },
    },
    {
        id: "costs-and-slippage",
        title: "Spread, slippage and the real cost of a trade",
        minutes: 6,
        summary: "Why a flat-looking round trip can still lose money.",
        body: [
            "The quoted price is not the price you get. Every round trip pays the spread once on the way in and once on the way out, so a trade that looks flat on a chart can still lose.",
            "Slippage is the gap between the price you expected and the price you received. It is not a fault: it is what happens when your order is larger than the size resting at the price you wanted, so the remainder walks up the book.",
            "Worked example: an instrument quoted at 100.00 bid and 100.20 ask. Buying at market costs the 0.20 spread immediately — 0.2% gone before the price moves at all. Selling back at the same quote costs another 0.2%. The market has to move 0.4% in your favour before you break even.",
            "Costs scale with activity, not with skill. A strategy that trades twenty times a day pays that spread twenty times a day, which is why high-frequency strategies need a low-frequency edge to survive.",
        ],
        takeaways: [
            "Price a round trip in spread before believing any backtest.",
            "Large orders walk the book; slice them or use limit prices.",
            "An illiquid instrument's wide spread is a guaranteed loss.",
        ],
        practice: { label: "Inspect a live spread", href: "/markets" },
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
        id: "why-retail-loses",
        title: "Why most people who trade lose",
        minutes: 7,
        summary: "Four mechanisms, none of which are about intelligence.",
        body: [
            "The honest summary of the evidence: most people who trade actively lose money over any period long enough to measure, and those who persist tend to lose more the more they trade. That is a claim about costs and competition, not about intelligence.",
            "Four mechanisms do most of the damage. Costs — spread, commission and tax are paid on every round trip. Overconfidence — people trade more after a win, not less. Leverage — it converts a survivable drawdown into a forced exit. And competition — the counterparty on the other side is often a firm whose entire business is pricing that instrument.",
            "None of that makes markets unbeatable. It means the bar is high, and the boring alternative — own a diversified basket, keep costs low, wait — has a very high success rate for almost no effort.",
            "The useful question is not 'can I beat the market?' but 'what would have to be true for me to beat it, and can I show that in my own record rather than in a story?'",
        ],
        takeaways: [
            "More trading usually means more cost, not more skill.",
            "A record of your own trades is the only evidence that counts.",
            "The default that works is low cost and a long horizon.",
        ],
        practice: { label: "Read 15 years of bars", href: "/history" },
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
        id: "cash-locks",
        title: "Why your cash gets locked",
        minutes: 5,
        summary: "Reservations, releases, and why a balance can look smaller than it is.",
        body: [
            "When you place a limit order to buy, the platform does not wait for the fill to reserve the cash. It holds the amount immediately, so the same balance cannot be promised twice.",
            "That hold is a reservation, not a payment. It shows as locked, and it is released in one of three ways: the order fills and the hold becomes a position, you cancel it and the hold returns, or it expires and the hold returns.",
            "This is why a balance can look smaller than expected while an order is resting, and why cancelling is the fastest way to get buying power back. It is also why two orders cannot each spend the same cash.",
            "The same mechanism sits under a withdrawal request: the amount is reserved while it waits for review, and released when it is cancelled or settled.",
        ],
        takeaways: [
            "Locked cash is reserved, not spent.",
            "Cancel an order to release its reservation immediately.",
            "An insufficient-funds rejection usually means the cash is already committed elsewhere.",
        ],
        practice: { label: "Open the funding page", href: "/funding" },
    },
    {
        id: "trade-journal",
        title: "Keep a journal",
        minutes: 5,
        summary: "The only instrument that measures whether you have an edge.",
        body: [
            "A journal is the only thing that measures whether you have an edge. Without one you remember your best trades and forget the rest, which is exactly how a losing record comes to feel like a winning one.",
            "Record five fields per trade: instrument, direction, entry, exit, and the reason for each. Add the size, the cost paid in spread, and the worst point it reached against you before it worked.",
            "Review weekly, not after every trade. Count the trades, the win rate, the average win, the average loss and the total cost. If the average win is not larger than the average loss, a high win rate is not enough.",
            "The journal's real value is the reason column. Patterns in your reasons are your strategy; patterns in your results are whether it works.",
        ],
        takeaways: [
            "Write the reason before the trade, not after.",
            "Measure cost and adverse movement per trade, not just the result.",
            "Review on a schedule; reviewing after every trade teaches nothing.",
        ],
        practice: { label: "Review your orders", href: "/orders" },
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
    {
        title: "Khan Academy",
        publisher: "YouTube",
        kind: "video",
        level: "beginner",
        href: "https://www.youtube.com/@khanacademy",
        why: "Slow, patient explanations of the arithmetic behind returns, compounding and valuation. Useful when a term appears and you need the mechanics rather than an opinion.",
    },
    {
        title: "Principles by Ray Dalio",
        publisher: "YouTube",
        kind: "video",
        level: "beginner",
        href: "https://www.youtube.com/@PrinciplesbyRayDalio",
        why: "The clearest short explanation of credit, cycles and why debt matters. Watch the economic-machine series before reading any macro commentary.",
    },
    {
        title: "Patrick Boyle",
        publisher: "YouTube",
        kind: "video",
        level: "intermediate",
        href: "https://www.youtube.com/@PBoyle",
        why: "A former quant and finance lecturer who takes market blowups apart with primary sources. Good on how instruments behave under stress.",
    },
    {
        title: "Chat With Traders",
        publisher: "YouTube",
        kind: "video",
        level: "intermediate",
        href: "https://www.youtube.com/@ChatWithTradersPodcast",
        why: "Long interviews with working traders. The value is hearing professionals describe risk and process, not copying the strategy details.",
    },
    {
        title: "Two Cents",
        publisher: "PBS",
        kind: "video",
        level: "beginner",
        href: "https://www.youtube.com/@TwoCentsPBS",
        why: "Plain explanations of compounding, fees and the maths of long-horizon investing, made for people who are not finance graduates.",
    },
    {
        title: "Marketplace APM",
        publisher: "American Public Media",
        kind: "video",
        level: "beginner",
        href: "https://www.youtube.com/@marketplaceAPM",
        why: "Daily business and economic reporting with context. Useful for learning to read economic news without being tempted to trade on it.",
    },
    {
        title: "Financial Times",
        publisher: "YouTube",
        kind: "video",
        level: "intermediate",
        href: "https://www.youtube.com/@FinancialTimes",
        why: "Visual journalism and market explainers. A reasonable benchmark for how a serious financial publication frames a story.",
    },
    {
        title: "Morningstar",
        publisher: "YouTube",
        kind: "video",
        level: "intermediate",
        href: "https://www.youtube.com/@Morningstar",
        why: "Research-led commentary on funds and valuation, showing how professional analysts justify a price rather than predict one.",
    },
];
