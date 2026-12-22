import { api, useLive, type DishStatus, type KitchenDish, type Snapshot } from "../api";
import { Button, ErrorNote, StaffShell, due, useAction } from "../ui";

const COLUMNS: [DishStatus, string, string][] = [
  ["queued", "To cook", "Nothing waiting."],
  ["preparing", "Cooking", "Nothing on the stove."],
  ["ready", "Ready to serve", "Nothing waiting for a waiter."],
];

export default function Kitchen() {
  const { data, online } = useLive();
  if (!data) return <StaffShell title="Kitchen" online={online}>Loading…</StaffShell>;
  return (
    <StaffShell title="Kitchen" online={online}>
      <div className="grid items-start gap-6 md:grid-cols-3">
        {COLUMNS.map(([status, name, empty]) => {
          const dishes = data.dishes.filter((d) => d.status === status);
          return (
            <section key={status} className="space-y-3">
              <h2 className="text-lg font-bold">
                {name} <span className="font-normal text-muted">{dishes.length || ""}</span>
              </h2>
              {dishes.length === 0 && <p className="rounded-xl bg-panel p-5 text-muted">{empty}</p>}
              {dishes.map((d) => (
                <Ticket key={d.id} dish={d} data={data} />
              ))}
            </section>
          );
        })}
      </div>
    </StaffShell>
  );
}

function Ticket({ dish: d, data }: { dish: KitchenDish; data: Snapshot }) {
  const { busy, error, run } = useAction();
  const left = (Date.parse(d.due_at!) - Date.parse(data.server_time)) / 1000;
  const tone = left < 0 ? "border-coral" : left <= data.due_soon_s ? "border-amber" : "border-transparent";
  const text = left < 0 ? "text-coral" : left <= data.due_soon_s ? "text-amber" : "text-muted";
  const move = (status: string) => run(() => api("POST", `/dishes/${d.id}/${status}`));
  return (
    <article className={`space-y-3 rounded-xl border bg-panel p-4 ${tone}`}>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-2xl font-bold">{d.table}</span>
        <span className={`text-sm font-semibold tabular-nums ${text}`}>{due(d.due_at!, data.server_time)}</span>
      </div>
      <p className="text-lg">
        {d.qty} × {d.name}
        {d.note && <span className="block text-sm text-amber">{d.note}</span>}
        {d.revised_due_at && (
          <span className="block text-sm text-muted">Guests told: {due(d.revised_due_at, data.server_time)}</span>
        )}
      </p>
      <div className="flex flex-wrap gap-2">
        {d.status === "queued" && (
          <Button look="primary" disabled={busy} onClick={() => move("preparing")}>
            Start
          </Button>
        )}
        {d.status === "preparing" && (
          <Button look="primary" disabled={busy} onClick={() => move("ready")}>
            Ready
          </Button>
        )}
        {d.status === "ready" ? (
          <Button disabled={busy} onClick={() => move("delivered")}>
            Delivered
          </Button>
        ) : (
          <>
            <Button disabled={busy} onClick={() => run(() => api("POST", `/dishes/${d.id}/eta`, { minutes: 5 }))}>
              5 more min
            </Button>
            <Button look="quiet" disabled={busy} onClick={() => move("cancelled")}>
              Cancel dish
            </Button>
          </>
        )}
      </div>
      <ErrorNote>{error}</ErrorNote>
    </article>
  );
}
