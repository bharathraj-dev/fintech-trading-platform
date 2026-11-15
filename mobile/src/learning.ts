export type MobileLesson = {
    id: string;
    title: string;
    minutes: number;
    summary: string;
    body: string[];
    takeaways: string[];
};

/**
 * The phone curriculum is deliberately shorter than the web one: six foundational
 * lessons that answer what a market is, how a price forms, and what to do first.
 * The web version carries the rest (costs, position sizing arithmetic, journaling,
 * the evidence on retail outcomes), and the Learn screen links out to it rather than
 * pretending the app is the whole course.
 */
export const MOBILE_LESSONS: MobileLesson[] = [
    {
        id: "what-is-a-market",
        title: "What a stock market actually is",
        minutes: 4,
        summary: "An exchange is a rulebook plus a matching engine.",
        body: [
            "A share is a unit of ownership in a company, and the stock market is where those units change hands. It is not a building and not a source of money: it is a marketplace that lets a buyer and a seller agree on a price at the same moment.",
            "Four parties sit between you and that agreement. Your broker holds your account and sends your order. The exchange matches orders and publishes prices. The clearing house guarantees settlement so neither side can walk away. The regulator sets the rules and audits everyone.",
            "Prices move because the queue of buyers and sellers changes. New information changes what people will pay, and the price moves to wherever the next trade clears.",
        ],
        takeaways: [
            "You never buy from 'the market'; you buy from a specific counterparty at a specific price.",
            "Prices reflect expectations, not fairness.",
        ],
    },
    {
        id: "how-a-price-forms",
        title: "How a price forms: the order book",
        minutes: 5,
        summary: "Bid, ask, spread, and why a market order can cost more than you expected.",
        body: [
            "Every instrument has two queues: bids, which are what buyers will pay, and asks, which are what sellers will accept. The best bid is the highest price someone will pay right now; the best ask is the lowest price someone will accept. The gap between them is the spread.",
            "A market order crosses the spread immediately and takes whatever is available, which can be several prices if your size is larger than the top level. A limit order joins the queue and waits, guaranteeing the price but not the execution.",
            "Your order only executes when it meets a counterparty. If you bid 100.00 and nobody is selling at 100.00, you wait — which is why an order can sit in 'accepted' for hours.",
        ],
        takeaways: [
            "Market order: certainty of execution, no certainty of price.",
            "Limit order: certainty of price, no certainty of execution.",
            "A wide spread is a real cost, paid on every round trip.",
        ],
    },
    {
        id: "order-types",
        title: "Order types and time in force",
        minutes: 5,
        summary: "Market, limit and stop — and the fourth decision nobody mentions.",
        body: [
            "An order has three parts: what to trade, which side, and how you are willing to have it executed. The first two are obvious. The third is where most of the cost and the confusion lives.",
            "A market order says 'fill now at whatever is available' and hands you the spread as a cost. A limit order says 'fill at this price or better, otherwise wait' and hands you the risk of not trading.",
            "A stop order sits dormant until the market trades through a trigger, then becomes a market order — a reasonable exit and a poor entry, because once it fires you have no price control.",
            "Time in force decides how long the instruction lives. Good till cancelled rests until you cancel it, day dies at the close, immediate-or-cancel takes what it can now and drops the rest, and fill-or-kill completes in full or not at all.",
        ],
        takeaways: [
            "A stop order becomes a market order when it triggers — it does not cap your loss.",
            "A resting order holds cash until it resolves.",
        ],
    },
    {
        id: "where-profit-comes-from",
        title: "Where profit actually comes from",
        minutes: 5,
        summary: "Capital gains, dividends, and the uncomfortable truth about active trading.",
        body: [
            "There are exactly three sources of return from owning a share: the price rises, the company pays a dividend, or you trade against someone else's mistake.",
            "The first two are the return of the business itself — earnings growth and cash distribution. Over long periods that is where most equity return comes from, and it is available to anyone who holds a diversified basket.",
            "The third is zero-sum before costs and negative-sum after them. Every trade has a winner and a loser, and both pay a spread. Consistently extracting money from other informed participants is a profession, not a side effect of enthusiasm.",
        ],
        takeaways: [
            "Long-run returns come from business earnings, not from clever timing.",
            "Trading is negative-sum after costs.",
        ],
    },
    {
        id: "risk-and-sizing",
        title: "Risk, drawdown and position sizing",
        minutes: 5,
        summary: "The only part of trading you fully control.",
        body: [
            "Drawdown is the fall from a peak to the following trough. A 50% drawdown requires a 100% gain to recover, which is why the size of the fall matters more than the size of the rise.",
            "Position sizing is the decision of how much capital one idea may risk. A common professional starting point is 1–2% per idea, so a run of losses is survivable and one good year does not define your outcome.",
            "Leverage multiplies both directions and adds a funding cost. It converts an uncomfortable drawdown into a forced exit at the worst possible moment, because margin calls do not wait for your thesis to be proven right.",
        ],
        takeaways: [
            "Losses and gains are asymmetric: -50% needs +100% to break even.",
            "Decide the maximum loss before you enter, not after.",
        ],
    },
    {
        id: "first-thirty-days",
        title: "Your first thirty days",
        minutes: 4,
        summary: "A concrete sequence that costs nothing and teaches the most.",
        body: [
            "Week 1 — learn the mechanics. Place a few limit orders on this platform's paper account, cancel them, and watch the reserved cash move and come back.",
            "Week 2 — study one instrument. Open the history archive, note its worst drawdown, and ask whether you could hold through that number without selling at the bottom.",
            "Week 3 — write a rule: one sentence covering entry, exit and maximum loss. If you cannot state it before entering, you have an impulse rather than a strategy.",
            "Week 4 — review. Count your trades, wins, losses and the cost of the spread. Most people discover their edge was smaller than their costs. That lesson is nearly free here and expensive in a live account.",
        ],
        takeaways: [
            "Practise mechanics until they are automatic.",
            "Never trade without a written exit.",
        ],
    },
];