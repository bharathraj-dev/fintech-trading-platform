"use client";

import { useState } from "react";
import type { Instrument } from "../../lib/types";
import { api } from "../../lib/api";
import { Button } from "../ui/Button";
import { ErrorState } from "../ui/ErrorState";

export function OrderForm({
  instruments,
  onSubmit,
}: {
  instruments: Instrument[];
  onSubmit?: (payload: Record<string, string>) => Promise<void>;
}) {
  const [instrumentId, setInstrumentId] = useState("");
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [quantity, setQuantity] = useState("");
  const [price, setPrice] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setSuccess("");

    if (!instrumentId || !quantity || !price || Number(quantity) <= 0 || Number(price) <= 0) {
      setError("Choose an instrument and enter positive quantity and limit price.");
      return;
    }

    setSubmitting(true);
    try {
      if (onSubmit) {
        await onSubmit({
          instrument_id: instrumentId,
          side,
          type: "LIMIT",
          quantity,
          limit_price: price,
          idempotency_key: crypto.randomUUID(),
        });
      } else {
        await api.createOrder({
          instrument_id: instrumentId,
          side,
          type: "LIMIT",
          quantity,
          limit_price: price,
        });
      }
      setSuccess("Order submitted successfully!");
      setQuantity("");
      setPrice("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Order submission failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="form-grid" onSubmit={submit}>
      <label>
        Instrument
        <select
          className="select"
          value={instrumentId}
          onChange={(event) => setInstrumentId(event.target.value)}
        >
          <option value="">Select instrument</option>
          {instruments.map((instrument) => (
            <option key={instrument.instrument_id} value={instrument.instrument_id}>
              {instrument.symbol}
            </option>
          ))}
        </select>
      </label>

      <div className="form-row">
        <label>
          Side
          <select
            className="select"
            value={side}
            onChange={(event) => setSide(event.target.value as "BUY" | "SELL")}
          >
            <option value="BUY">BUY</option>
            <option value="SELL">SELL</option>
          </select>
        </label>
        <label>
          Quantity
          <input
            className="input"
            inputMode="decimal"
            placeholder="0.00"
            value={quantity}
            onChange={(event) => setQuantity(event.target.value)}
          />
        </label>
      </div>

      <label>
        Limit price
        <input
          className="input"
          inputMode="decimal"
          placeholder="0.00"
          value={price}
          onChange={(event) => setPrice(event.target.value)}
        />
      </label>

      {error && <ErrorState message={error} />}
      {success && <p className="success-text" style={{ color: "var(--accent-green, #10b981)" }}>{success}</p>}

      <Button disabled={submitting || instruments.length === 0}>
        {submitting ? "Submitting..." : "Submit order"}
      </Button>
    </form>
  );
}
