"""Troubleshooting and how-to answers.

Most support traffic on a trading platform is not a market question: it is "I cannot
log in", "my order is not filling", "where did my deposit go". Those answers are
procedures, not prose, and they must be identical every time — a language model
paraphrasing them is a liability, so they live here as data and the engine serves
them verbatim.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FaqEntry:
    id: str
    question: str
    keywords: tuple[str, ...]
    answer: str
    steps: tuple[str, ...]
    page: str | None = None


FAQ_ENTRIES: tuple[FaqEntry, ...] = (
    FaqEntry(
        id="login-failed",
        question="I cannot log in",
        keywords=(
            "can't log in",
            "cant log in",
            "cannot log in",
            "log in",
            "login",
            "sign in",
            "signin",
            "invalid credentials",
            "wrong password",
            "locked out",
            "not letting me in",
            "session expired",
            "signed me out",
        ),
        answer=(
            "A rejected sign-in is almost always the email address or the password. The platform deliberately "
            "returns one message for both, so it cannot be used to discover which addresses are registered."
        ),
        steps=(
            "Open **Login** and check the email address character by character — a typo there produces the same error as a wrong password.",
            "If the password is the problem, use **Forgot password** to email yourself a reset link.",
            "Verification is a separate step from signing in: an unverified address still signs in, so it is not what is blocking you.",
            "An account that has been closed is refused regardless of the password. If you closed it yourself, create a new one — the old address is released for reuse.",
        ),
        page="Login",
    ),
    FaqEntry(
        id="password-reset",
        question="How do I reset my password?",
        keywords=(
            "forgot password",
            "forgot my password",
            "reset password",
            "reset my password",
            "password reset",
            "change my password",
            "can't remember my password",
            "remember my password",
        ),
        answer=(
            "A reset is a two-step flow: request a link, then set a new password from that link. The link is single-use "
            "and expires, so an old email will not work twice."
        ),
        steps=(
            "Open **Forgot password** and enter the email address on the account.",
            "Open the newest reset email and follow its link — request a fresh one if the link has expired.",
            "Set a new password on the **Reset password** page and sign in with it.",
            "Reset links do not change your balances, open orders or positions. Nothing in the account is lost.",
        ),
        page="Forgot password",
    ),
    FaqEntry(
        id="verify-email",
        question="I did not receive the verification email",
        keywords=(
            "verify email",
            "verification email",
            "verify my email",
            "email not verified",
            "didn't receive",
            "did not receive",
            "no email",
            "confirmation email",
            "resend verification",
        ),
        answer=(
            "Verification mail is sent from the platform's mail provider, and it is the one message most likely to be "
            "filtered. The account stays unverified until the link in that mail is opened."
        ),
        steps=(
            "Search the mailbox for the sender shown in **Verify email**, including spam and promotions folders.",
            "Request a new link from **Verify email** — the newest message is the only valid one.",
            "If your mail provider greylists the message, wait a few minutes and request again rather than reusing the old link.",
            "Verification does not block trading on this platform; it marks the address as confirmed on the account screen, and support will ask for it before changing account data.",
        ),
        page="Verify email",
    ),
    FaqEntry(
        id="deposit-not-credited",
        question="My deposit has not appeared",
        keywords=(
            "deposit not",
            "deposit didn't",
            "deposit did not",
            "deposit pending",
            "deposit failed",
            "deposit missing",
            "deposit",
            "funding",
            "funding not",
            "how do i deposit",
            "add funds",
            "add money",
            "top up",
            "fund my account",
            "fund my wallet",
        ),
        answer=(
            "A paper deposit is credited to the wallet as soon as the funding request is accepted, so a balance that "
            "has not moved means the request itself did not go through."
        ),
        steps=(
            "Open **Funding** and read the most recent request. A completed entry has already posted to the ledger.",
            "Check the amount and asset: the request is recorded against one asset, and a USD balance will not show a EUR deposit.",
            "Start a new deposit from **Funding** rather than repeating a failed one — a failed request posts no ledger entry, so nothing was lost.",
            "If the request shows as completed but the balance is unchanged, reload **Portfolio** once; balances are read from the wallet service, not cached in the page.",
        ),
        page="Funding",
    ),
    FaqEntry(
        id="withdrawal-pending",
        question="Why is my withdrawal pending?",
        keywords=(
            "withdraw",
            "withdrawal",
            "withdrawals",
            "cash out",
            "cashing out",
            "move funds out",
        ),
        answer=(
            "A withdrawal is held as a reservation first and settled by a reviewer afterwards, which is why it can sit in "
            "a pending state instead of completing instantly. The money is locked, not gone."
        ),
        steps=(
            "Open **Funding** and find the withdrawal. While it is pending, the amount is locked and the rest of the balance is still available.",
            "There is no self-service cancel for a withdrawal: it is queued for review, so it clears when a reviewer approves or rejects it.",
            "If you need the funds back sooner, send the request from **Support** and quote the withdrawal's reference.",
            "Once it is reviewed the reservation becomes a settled ledger entry, and the amount leaves the available balance. This is simulated money, so nothing leaves the platform.",
        ),
        page="Funding",
    ),
    FaqEntry(
        id="order-not-filling",
        question="My order is not filling",
        keywords=(
            "not filling",
            "not filled",
            "not being filled",
            "unfilled",
            "order pending",
            "pending order",
            "stuck",
            "resting",
            "how long does an order take",
            "no execution",
        ),
        answer=(
            "An order that rests is working correctly. A limit order guarantees a price, not an execution: it waits in the "
            "book until a counterparty is willing to trade at your price."
        ),
        steps=(
            "Open **Orders** and read the state. `accepted` means it is live in the book, not failed.",
            "Compare your limit price with the best bid and ask on **Markets**. A buy above the ask or a sell below the bid is marketable and should fill; a price inside the spread will wait.",
            "Check the time in force. `gtc` rests indefinitely, `day` is cancelled at the close, `ioc` and `fok` expire immediately if they cannot complete.",
            "Cancel it from **Orders** if you no longer want the exposure — the reserved cash is returned when the cancel settles.",
        ),
        page="Orders",
    ),
    FaqEntry(
        id="order-rejected",
        question="My order was rejected",
        keywords=(
            "rejected",
            "rejection",
            "rejected my order",
            "order failed",
            "risk rejected",
            "insufficient funds",
            "not enough cash",
            "error placing",
            "would not accept my order",
        ),
        answer=(
            "A rejection is the risk layer or the book refusing the order before it rests, and it always carries a reason. "
            "The order is not partially placed — nothing was reserved, so no cash is held by it."
        ),
        steps=(
            "Open **Orders** and confirm the order is `rejected`. A rejected order holds no reservation, which is why the available balance did not change.",
            "The reason arrives in the message shown when the order was refused, and in the audit trail; it is not stored on the order row, so note it at the time.",
            "`RISK_FAILURE_CODE_INSUFFICIENT_MARGIN` or an insufficient-funds message means the cash or buying power is already committed to resting orders — cancel one and retry.",
            "`RISK_FAILURE_CODE_INVALID_PRICE` means the limit price is not on the instrument's tick increment; move it to the nearest valid tick.",
            "`RISK_FAILURE_CODE_QUANTITY_LIMIT` or `RISK_FAILURE_CODE_POSITION_LIMIT` means the size is above the configured cap — reduce the quantity.",
            "`RISK_FAILURE_CODE_TRADING_DISABLED` or `RISK_FAILURE_CODE_STALE_MARKET_DATA` is a platform condition, not your order; wait for the feed to recover and resubmit.",
            "`SELF_TRADE_PREVENTED` means you already have a resting order on the other side at that price. Cancel that order first.",
        ),
        page="Orders",
    ),
    FaqEntry(
        id="partial-fill",
        question="Why was my order only partly filled?",
        keywords=(
            "partially filled",
            "partial fill",
            "partially",
            "half filled",
            "only part of",
        ),
        answer=(
            "A fill happens against whoever is resting at your price. If only part of the size was available there, you get "
            "a partial fill and the remainder keeps working."
        ),
        steps=(
            "Open **Orders** and compare the filled quantity with the ordered quantity; the remainder is still live.",
            "The reserved cash covers the unfilled remainder only — a partial fill releases the portion that executed.",
            "Cancel the remainder from **Orders** if you want to flatten the position, or leave it resting if the price is still acceptable.",
            "On a market order a partial fill means the book ran out of size; the rest of the order was cancelled rather than repriced.",
        ),
        page="Orders",
    ),
    FaqEntry(
        id="cancel-order",
        question="How do I cancel an order?",
        keywords=(
            "cancel order",
            "cancel my order",
            "cancel a trade",
            "cancel the order",
            "remove my order",
        ),
        answer=(
            "Cancelling a resting order returns the cash it reserved. Only a resting order can be cancelled — once it has "
            "filled, the position is yours and the way out is an opposing order."
        ),
        steps=(
            "Open **Orders** and find the order in `accepted` or `partially_filled` state.",
            "Cancel it from the row. The reservation is released as soon as the cancel settles, and the available balance returns.",
            "Confirm on **Portfolio** that the reserved amount moved back to available.",
            "To exit a filled position, place an opposing order for the filled quantity instead of cancelling.",
        ),
        page="Orders",
    ),
    FaqEntry(
        id="prices-not-updating",
        question="Prices are not updating",
        keywords=(
            "not updating",
            "not loading",
            "stale price",
            "prices wrong",
            "wrong price",
            "disconnected",
            "websocket",
            "web socket",
            "socket",
            "live data",
            "market data",
            "not refreshing",
        ),
        answer=(
            "Live prices arrive over a WebSocket, so a page can look alive while the stream is down. The REST snapshot is "
            "only the starting point; it does not refresh itself."
        ),
        steps=(
            "Look for the connection indicator on **Markets** — a disconnected badge means the stream, not the data, is the problem.",
            "Reload the page once. The stream reconnects on load, and a reconnect after a long sleep is the usual fix.",
            "Compare the displayed price with the last close on **History**. Archived bars are written once a day and are not expected to move intraday.",
            "If every page is stale, the feed is down rather than your session — the platform is still safe to browse, and nothing is lost while it recovers.",
        ),
        page="Markets",
    ),
    FaqEntry(
        id="balance-missing",
        question="My balance is missing or zero",
        keywords=(
            "balance is zero",
            "balance is 0",
            "zero balance",
            "no balance",
            "empty wallet",
            "nothing in my account",
            "portfolio is empty",
            "portfolio empty",
            "balances missing",
            "where is my money",
            "lost my money",
        ),
        answer=(
            "A wallet starts empty until it is funded, and a balance only shows an asset that exists on the account. There is "
            "no separate cash balance that can go missing."
        ),
        steps=(
            "Open **Funding** and check whether a deposit has been made for that asset at all.",
            "Check **Portfolio** for the asset column — a USD deposit will not appear as EUR, and an unfunded asset is absent rather than zero.",
            "If cash is locked, open **Orders**: locked funds are reservations against resting orders and return when you cancel.",
            "Nothing is lost by a disconnect or a reload. Balances are read from the wallet service on every request, so a stale screen is a rendering issue, not a missing balance.",
        ),
        page="Portfolio",
    ),
    FaqEntry(
        id="account-data",
        question="How do I delete my account or export my data?",
        keywords=(
            "delete my account",
            "delete account",
            "close my account",
            "remove my account",
            "remove my data",
            "export my data",
            "download my data",
            "gdpr",
            "data protection",
        ),
        answer=(
            "Deletion is a signed-in action on the account screen, not a support request. It closes the account, cancels "
            "resting orders, and erases the identity while keeping the ledger."
        ),
        steps=(
            "Open **Account** and use the delete-account action. It asks for your password again, because it revokes every session and token.",
            "Resting orders are cancelled first. If that fails the account stays open on purpose, so nothing can fill against a closed account.",
            "The email address and username are replaced with placeholders and released for reuse, the password is deleted, and the account is marked closed.",
            "Balances, ledger history and the audit trail are retained: the ledger has to stay balanced, and the audit table is append-only by design. Ask **Support** if you want a copy of your data — there is no self-service export.",
        ),
        page="Account",
    ),
    FaqEntry(
        id="simulated-money",
        question="Is this real money?",
        keywords=(
            "is this real money",
            "real money",
            "fake money",
            "simulated",
            "am i trading real",
            "is this a simulation",
            "play money",
        ),
        answer=(
            "No. Everything here is simulated. Balances, orders, fills and prices are produced by the platform's own "
            "matching engine and archived market data, and no order moves real funds."
        ),
        steps=(
            "Every screen carries the *simulated markets* label in the sidebar, and the **Learn** page states the full position.",
            "Treat a fill as a lesson in mechanics, not as income or loss.",
            "Never connect a real brokerage account or real payment details to this platform.",
            "The **Learn** page explains why practising with simulated money is the point.",
        ),
        page="Dashboard",
    ),
    FaqEntry(
        id="mobile-app",
        question="The mobile app will not install or open",
        keywords=(
            "mobile app",
            "install the app",
            "app store",
            "play store",
            "testflight",
            "can't install",
            "cannot install",
            "app crashes",
            "app keeps crashing",
            "blank screen",
        ),
        answer=(
            "The mobile client is a separate build that points at a deployed API. A build made with the placeholder URL can "
            "start and then fail to reach the platform, which looks like a crash."
        ),
        steps=(
            "Check the server address the build was made with — a placeholder host cannot reach any deployment.",
            "If the app opens but every screen is empty, the API is unreachable rather than broken; confirm the site loads in a browser first.",
            "The installable web app is the fallback: open the site in a browser and use the install prompt, which needs no store account.",
            "Store builds require a developer account on each platform; that is a distribution cost, not a platform requirement.",
        ),
        page="Support",
    ),
)


def normalise(text: str) -> str:
    """Lowercase, unify apostrophes and collapse whitespace so 'can’t log in' matches 'can't log in'."""
    cleaned = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    return " ".join(cleaned.split())


def match_faq(message: str) -> FaqEntry | None:
    """Return the entry whose longest keyword appears in the message.

    Longest-match-first is what keeps "my order was rejected" from resolving to the
    generic order guidance: the specific phrase always outranks the generic word.
    """
    text = normalise(message)
    best: FaqEntry | None = None
    best_length = 0
    for entry in FAQ_ENTRIES:
        for keyword in entry.keywords:
            if len(keyword) > best_length and keyword in text:
                best, best_length = entry, len(keyword)
    return best


def render_faq(entry: FaqEntry) -> str:
    heading = entry.question if entry.question.endswith(("?", ".", "!")) else f"{entry.question}."
    lines = [f"**{heading}** {entry.answer}", ""]
    lines.extend(f"{index}. {step}" for index, step in enumerate(entry.steps, start=1))
    if entry.page:
        lines.append("")
        lines.append(f"Related: **{entry.page}**.")
    return "\n".join(lines)