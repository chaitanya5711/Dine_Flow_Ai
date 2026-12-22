import { useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { BillLines } from "../BillPanel";
import { api, usePoll, type AlertKind, type Bill, type Dish, type MenuItem, type TableStatus } from "../api";
import { Button, ErrorNote, Logo, due, rupees, useAction } from "../ui";

const REQUESTS: [AlertKind, string][] = [
  ["assistance", "Call a waiter"],
  ["water", "Ask for water"],
  ["bill", "Ask for the bill"],
];

interface Info {
  label: string;
  status: TableStatus;
  server_time: string;
  requests: Partial<Record<AlertKind, "open" | "acknowledged">>;
  items: Dish[];
  bill: Bill | null;
}

export default function TablePage() {
  const { code } = useParams();
  const { data, error, refresh } = usePoll<Info>(`/t/${code}`);
  if (!data)
    return (
      <main className="mx-auto max-w-md space-y-8 px-5 py-8">
        <Logo />
        {error ? (
          <ErrorNote>
            {error.status === 404 ? "This table code is not valid. Please scan the code again." : error.message}
          </ErrorNote>
        ) : (
          <p>Loading…</p>
        )}
      </main>
    );
  const inUse = !["ready", "cleaning"].includes(data.status);
  return (
    <main className="mx-auto max-w-md space-y-10 px-5 pt-8 pb-32">
      <div>
        <Logo />
        <h1 className="mt-10 text-3xl font-bold">Table {data.label}</h1>
        {!inUse && <p className="mt-2 text-muted">This table is not in use yet. Please ask a member of staff.</p>}
      </div>
      <ErrorNote>{error?.message}</ErrorNote>
      {inUse && (
        <>
          {data.items.length > 0 && <Orders data={data} />}
          <Requests data={data} code={code!} refresh={refresh} />
          {!data.bill?.paid && <Menu code={code!} onOrdered={refresh} />}
          {data.bill && data.bill.lines.length > 0 && <GuestBill bill={data.bill} />}
        </>
      )}
    </main>
  );
}

function progress(d: Dish, now: string) {
  if (d.status === "placed") return "Waiting for a waiter to confirm";
  if (d.status === "delivered") return "Served";
  if (d.status === "cancelled") return "Cancelled";
  if (d.status === "ready") return "Ready, on its way";
  const at = d.revised_due_at ?? d.due_at!;
  if (Date.parse(at) < Date.parse(now)) return "Taking longer than planned. Our staff have been told.";
  return `${d.status === "queued" ? "In the kitchen" : "Being cooked"}, expected ${due(at, now)}`;
}

function Orders({ data }: { data: Info }) {
  return (
    <section aria-live="polite">
      <h2 className="text-lg font-bold">Your order</h2>
      <ul className="mt-3 divide-y divide-line rounded-xl bg-panel px-4">
        {data.items.map((d) => (
          <li key={d.id} className="py-3">
            {d.qty} × {d.name}
            <span className={`block text-sm ${d.status === "delivered" ? "text-mint" : "text-muted"}`}>
              {progress(d, data.server_time)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Menu({ code, onOrdered }: { code: string; onOrdered: () => void }) {
  const { data: menu } = usePoll<MenuItem[]>("/menu", 15000);
  const [cart, setCart] = useState<Record<number, number>>({});
  const [note, setNote] = useState("");
  const key = useRef(newKey());
  const { busy, error, run } = useAction();
  if (!menu) return <p>Loading the menu…</p>;

  const add = (id: number, by: number) => {
    key.current = newKey(); // a changed cart is a different order
    setCart((c) => ({ ...c, [id]: Math.min(20, Math.max(0, (c[id] ?? 0) + by)) }));
  };
  const chosen = menu.filter((m) => cart[m.id] > 0 && m.available);
  const count = chosen.reduce((n, m) => n + cart[m.id], 0);
  const total = chosen.reduce((n, m) => n + cart[m.id] * m.price, 0);
  const names = new Set(chosen.map((m) => m.name));
  const pairings = menu.filter(
    (m) => m.available && !names.has(m.name) && chosen.some((c) => c.pairs_with.includes(m.name)),
  );
  const order = () =>
    run(async () => {
      await api("POST", `/t/${code}/orders`, {
        client_key: key.current,
        items: chosen.map((m) => ({ menu_id: m.id, qty: cart[m.id], note })),
      });
      key.current = newKey();
      setCart({});
      setNote("");
      onOrdered();
      scrollTo({ top: 0, behavior: "smooth" });
    });

  return (
    <section className="space-y-6">
      <h2 className="text-lg font-bold">Menu</h2>
      {[...new Set(menu.map((m) => m.category))].map((category) => (
        <div key={category}>
          <h3 className="text-sm font-semibold text-amber">{category}</h3>
          <ul className="mt-1 divide-y divide-line">
            {menu
              .filter((m) => m.category === category)
              .map((m) => (
                <li key={m.id} className={`flex items-center gap-3 py-3 ${m.available ? "" : "opacity-50"}`}>
                  <VegMark veg={m.veg} />
                  <span>
                    {m.name}
                    <span className="block text-sm text-muted">{m.available ? rupees(m.price) : "Sold out"}</span>
                  </span>
                  <Stepper name={m.name} count={cart[m.id] ?? 0} disabled={!m.available} onAdd={(n) => add(m.id, n)} />
                </li>
              ))}
          </ul>
        </div>
      ))}
      {count > 0 && (
        <div className="space-y-4 rounded-xl bg-panel p-4">
          {pairings.length > 0 && (
            <div className="space-y-2">
              <p className="text-sm font-semibold">Goes well with your order</p>
              <div className="flex flex-wrap gap-2">
                {pairings.map((m) => (
                  <Button key={m.id} onClick={() => add(m.id, 1)}>
                    Add {m.name}, {rupees(m.price)}
                  </Button>
                ))}
              </div>
            </div>
          )}
          <label className="block text-sm font-semibold">
            Allergies or requests
            <input
              value={note}
              onChange={(e) => {
                key.current = newKey();
                setNote(e.target.value);
              }}
              maxLength={120}
              className="mt-2 h-12 w-full rounded-lg border border-line bg-ink px-4 font-normal"
            />
          </label>
        </div>
      )}
      {count > 0 && (
        <div className="fixed inset-x-0 bottom-0 border-t border-line bg-ink p-4">
          <div className="mx-auto max-w-md space-y-3">
            <ErrorNote>{error}</ErrorNote>
            <Button look="primary" className="min-h-14 w-full text-base" disabled={busy} onClick={order}>
              Order {count} {count === 1 ? "item" : "items"}, {rupees(total)} plus tax
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}

/** randomUUID needs https, and phones on the restaurant Wi-Fi may use plain http. */
function newKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

function VegMark({ veg }: { veg: boolean }) {
  return (
    <span
      role="img"
      aria-label={veg ? "Vegetarian" : "Not vegetarian"}
      className={`grid size-4 shrink-0 place-items-center rounded-sm border ${veg ? "border-mint" : "border-coral"}`}
    >
      <span className={`size-2 ${veg ? "rounded-full bg-mint" : "bg-coral [clip-path:polygon(50%_0,100%_100%,0_100%)]"}`} />
    </span>
  );
}

function Stepper({
  name,
  count,
  disabled,
  onAdd,
}: {
  name: string;
  count: number;
  disabled: boolean;
  onAdd: (by: number) => void;
}) {
  return (
    <span className="ml-auto flex shrink-0 items-center gap-2">
      {count > 0 && (
        <>
          <Button aria-label={`One fewer ${name}`} onClick={() => onAdd(-1)}>
            −
          </Button>
          <output className="w-5 text-center font-bold tabular-nums">{count}</output>
        </>
      )}
      <Button aria-label={`Add ${name}`} disabled={disabled} onClick={() => onAdd(1)}>
        {count > 0 ? "+" : "Add"}
      </Button>
    </span>
  );
}

function Requests({ data, code, refresh }: { data: Info; code: string; refresh: () => void }) {
  const { busy, error, run } = useAction();
  return (
    <section className="space-y-3" aria-live="polite">
      <h2 className="text-lg font-bold">Need something?</h2>
      {REQUESTS.filter(([kind]) => kind !== "bill" || !data.bill?.paid).map(([kind, name]) => {
        const state = data.requests[kind];
        return state ? (
          <p key={kind} className="rounded-lg border border-mint/50 bg-mint/10 px-4 py-4 text-sm">
            <span className="font-semibold">{name}: </span>
            {state === "open" ? "sent to our staff" : "someone is on the way"}
          </p>
        ) : (
          <Button
            key={kind}
            className="min-h-14 w-full text-base"
            disabled={busy}
            onClick={() => run(async () => (await api("POST", `/t/${code}/assist`, { kind }), refresh()))}
          >
            {name}
          </Button>
        );
      })}
      <ErrorNote>{error}</ErrorNote>
    </section>
  );
}

function GuestBill({ bill }: { bill: Bill }) {
  const [people, setPeople] = useState(1);
  return (
    <section>
      <h2 className="text-lg font-bold">{bill.paid ? "Paid, thank you" : "Your bill so far"}</h2>
      <div className="mt-3 space-y-4 rounded-xl bg-panel p-4">
        <BillLines bill={bill} />
        {!bill.paid && (
          <div className="flex items-center gap-3 border-t border-line pt-4 text-sm">
            <span>Split between</span>
            <Button aria-label="One fewer person" disabled={people <= 1} onClick={() => setPeople(people - 1)}>
              −
            </Button>
            <output className="font-bold tabular-nums">{people}</output>
            <Button aria-label="One more person" disabled={people >= 20} onClick={() => setPeople(people + 1)}>
              +
            </Button>
            {people > 1 && (
              <span className="ml-auto text-right font-bold tabular-nums">
                {rupees(Math.ceil(bill.total / people))} each
              </span>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
