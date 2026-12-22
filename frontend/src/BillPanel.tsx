import { useState } from "react";
import { api, usePoll, type Bill } from "./api";
import { Button, ErrorNote, rupees, useAction } from "./ui";

export function BillLines({ bill }: { bill: Bill }) {
  const row = "flex justify-between gap-4";
  return (
    <div className="space-y-1.5 text-sm tabular-nums">
      {bill.lines.map((l) => (
        <p key={l.id} className={row}>
          <span>
            {l.qty} × {l.name}
          </span>
          <span>{rupees(l.price * l.qty)}</span>
        </p>
      ))}
      <div className="space-y-1.5 border-t border-line pt-2 text-muted">
        {bill.discount > 0 && (
          <p className={row}>
            <span>Discount, {bill.discount_percent}%</span>
            <span>−{rupees(bill.discount)}</span>
          </p>
        )}
        <p className={row}>
          <span>Tax, {bill.tax_percent}%</span>
          <span>{rupees(bill.tax)}</span>
        </p>
      </div>
      <p className={`${row} text-base font-bold`}>
        <span>{bill.paid ? `Paid by ${bill.method === "upi" ? "UPI" : bill.method}` : "Total"}</span>
        <span>{rupees(bill.total)}</span>
      </p>
    </div>
  );
}

/** Staff view of one visit's bill: discount and recording the payment. */
export function BillPanel({ session }: { session: number }) {
  const { data: bill, refresh } = usePoll<Bill>(`/bills/${session}`);
  const { busy, error, run } = useAction();
  const [percent, setPercent] = useState("");
  if (!bill || !bill.lines.length) return null;
  const post = (path: string, body: unknown) =>
    run(async () => {
      try {
        await api("POST", `/bills/${session}/${path}`, body);
      } finally {
        refresh();
      }
    });
  return (
    <div className="space-y-4 rounded-lg border border-line p-4">
      <BillLines bill={bill} />
      {!bill.paid && (
        <>
          <form
            className="flex items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              post("discount", { percent: Number(percent) });
            }}
          >
            <label className="text-sm" htmlFor={`discount-${session}`}>
              Discount %
            </label>
            <input
              id={`discount-${session}`}
              type="number"
              min={0}
              max={100}
              step={1}
              required
              value={percent}
              onChange={(e) => setPercent(e.target.value)}
              className="h-11 w-20 rounded-lg border border-line bg-ink px-3"
            />
            <Button disabled={busy}>Apply</Button>
          </form>
          {bill.unserved > 0 ? (
            <p className="text-sm text-muted">
              {bill.unserved} {bill.unserved === 1 ? "dish is" : "dishes are"} still to be served before payment.
            </p>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm">Paid by</span>
              {(["upi", "card", "cash"] as const).map((method) => (
                <Button key={method} disabled={busy} onClick={() => post("pay", { method, total: bill.total })}>
                  {{ upi: "UPI", card: "Card", cash: "Cash" }[method]}
                </Button>
              ))}
            </div>
          )}
        </>
      )}
      <ErrorNote>{error}</ErrorNote>
    </div>
  );
}
