import type { DecimalValue } from "../../lib/types";

type Level = { price: DecimalValue; quantity: DecimalValue; order_count?: number };

export function OrderBook({ bids, asks }: { bids: Level[]; asks: Level[] }) {
  const calculateCumulative = (levels: Level[]) => {
    let running = 0;
    return levels.map((lvl) => {
      const q = Number(lvl.quantity) || 0;
      running += q;
      return {
        price: lvl.price,
        quantity: lvl.quantity,
        total: running,
        order_count: lvl.order_count,
      };
    });
  };

  const cumBids = calculateCumulative(bids);
  const cumAsks = calculateCumulative(asks);

  const maxBidTotal = cumBids.length > 0 ? cumBids[cumBids.length - 1].total : 0;
  const maxAskTotal = cumAsks.length > 0 ? cumAsks[cumAsks.length - 1].total : 0;
  const maxVolume = Math.max(maxBidTotal, maxAskTotal, 1);

  return (
    <div className="grid grid-2" style={{ gap: "1.5rem" }}>
      {/* Bids Column */}
      <div>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.5rem" }}>
          <h3 className="success" style={{ margin: 0, fontSize: "0.95rem", fontWeight: 600 }}>
            Bids ({bids.length})
          </h3>
          <span className="muted" style={{ fontSize: "0.75rem" }}>Cumulative Vol</span>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border-color, #e5e7eb)", color: "var(--muted, #6b7280)", textAlign: "right" }}>
                <th style={{ textAlign: "left", padding: "4px 8px" }}>Price</th>
                <th style={{ padding: "4px 8px" }}>Size</th>
                <th style={{ padding: "4px 8px" }}>Orders</th>
                <th style={{ padding: "4px 8px" }}>Total</th>
              </tr>
            </thead>
            <tbody>
              {cumBids.length === 0 ? (
                <tr>
                  <td colSpan={4} style={{ textAlign: "center", padding: "12px", color: "var(--muted, #9ca3af)" }}>
                    No active bids
                  </td>
                </tr>
              ) : (
                cumBids.map((level, index) => {
                  const pct = Math.min(100, Math.round((level.total / maxVolume) * 100));
                  return (
                    <tr
                      key={`bid-${index}`}
                      style={{
                        position: "relative",
                        textAlign: "right",
                        fontVariantNumeric: "tabular-nums",
                        borderBottom: "1px solid rgba(0,0,0,0.03)",
                      }}
                    >
                      <td
                        style={{
                          textAlign: "left",
                          padding: "4px 8px",
                          color: "var(--success, #10b981)",
                          fontWeight: 600,
                          position: "relative",
                          zIndex: 1,
                        }}
                      >
                        <div
                          style={{
                            position: "absolute",
                            left: 0,
                            top: 0,
                            bottom: 0,
                            width: `${pct}%`,
                            background: "rgba(16, 185, 129, 0.12)",
                            zIndex: -1,
                            pointerEvents: "none",
                          }}
                        />
                        {level.price}
                      </td>
                      <td style={{ padding: "4px 8px", position: "relative", zIndex: 1 }}>{level.quantity}</td>
                      <td style={{ padding: "4px 8px", color: "var(--muted, #6b7280)", position: "relative", zIndex: 1 }}>
                        {level.order_count ?? "—"}
                      </td>
                      <td style={{ padding: "4px 8px", color: "var(--muted, #6b7280)", position: "relative", zIndex: 1 }}>
                        {level.total.toFixed(2)}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Asks Column */}
      <div>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.5rem" }}>
          <h3 className="error" style={{ margin: 0, fontSize: "0.95rem", fontWeight: 600 }}>
            Asks ({asks.length})
          </h3>
          <span className="muted" style={{ fontSize: "0.75rem" }}>Cumulative Vol</span>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border-color, #e5e7eb)", color: "var(--muted, #6b7280)", textAlign: "right" }}>
                <th style={{ textAlign: "left", padding: "4px 8px" }}>Price</th>
                <th style={{ padding: "4px 8px" }}>Size</th>
                <th style={{ padding: "4px 8px" }}>Orders</th>
                <th style={{ padding: "4px 8px" }}>Total</th>
              </tr>
            </thead>
            <tbody>
              {cumAsks.length === 0 ? (
                <tr>
                  <td colSpan={4} style={{ textAlign: "center", padding: "12px", color: "var(--muted, #9ca3af)" }}>
                    No active asks
                  </td>
                </tr>
              ) : (
                cumAsks.map((level, index) => {
                  const pct = Math.min(100, Math.round((level.total / maxVolume) * 100));
                  return (
                    <tr
                      key={`ask-${index}`}
                      style={{
                        position: "relative",
                        textAlign: "right",
                        fontVariantNumeric: "tabular-nums",
                        borderBottom: "1px solid rgba(0,0,0,0.03)",
                      }}
                    >
                      <td
                        style={{
                          textAlign: "left",
                          padding: "4px 8px",
                          color: "var(--error, #ef4444)",
                          fontWeight: 600,
                          position: "relative",
                          zIndex: 1,
                        }}
                      >
                        <div
                          style={{
                            position: "absolute",
                            left: 0,
                            top: 0,
                            bottom: 0,
                            width: `${pct}%`,
                            background: "rgba(239, 68, 68, 0.12)",
                            zIndex: -1,
                            pointerEvents: "none",
                          }}
                        />
                        {level.price}
                      </td>
                      <td style={{ padding: "4px 8px", position: "relative", zIndex: 1 }}>{level.quantity}</td>
                      <td style={{ padding: "4px 8px", color: "var(--muted, #6b7280)", position: "relative", zIndex: 1 }}>
                        {level.order_count ?? "—"}
                      </td>
                      <td style={{ padding: "4px 8px", color: "var(--muted, #6b7280)", position: "relative", zIndex: 1 }}>
                        {level.total.toFixed(2)}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
