import { useEffect, useState } from "react";
import { api, useLive, type ServiceAlert, type Snapshot } from "../api";
import { ALERT_NAME, Button, ErrorNote, Floor, StaffShell, due, elapsed, useAction } from "../ui";

const KEY = "dineflow-waiter";

export default function Waiter() {
  const { data, online } = useLive();
  const [id, setId] = useState(() => Number(localStorage.getItem(KEY)) || null);
  const { error, run } = useAction();
  const me = data?.waiters.find((w) => w.id === id);
  const mine = data?.alerts.filter((a) => a.waiter_id === id) ?? [];
  const waiting = mine.filter((a) => a.status === "open").length;

  useEffect(() => {
    document.title = waiting ? `(${waiting}) Waiter, DineFlow` : "Waiter, DineFlow";
  }, [waiting]);

  const pick = (next: number | null) => {
    if (next) localStorage.setItem(KEY, String(next));
    else localStorage.removeItem(KEY);
    setId(next);
  };

  if (!data) return <StaffShell title="Waiter" online={online}>Loading…</StaffShell>;
  if (!me)
    return (
      <StaffShell title="Who are you?" online={online}>
        <div className="grid max-w-xl gap-3">
          {data.waiters.map((w) => (
            <Button key={w.id} className="min-h-14 text-left text-base" onClick={() => pick(w.id)}>
              {w.name}, section {w.section}
            </Button>
          ))}
        </div>
      </StaffShell>
    );

  const others = data.alerts.filter((a) => a.waiter_id !== id && a.status === "open");
  return (
    <StaffShell
      title={`${me.name}, section ${me.section}`}
      online={online}
      right={
        <>
          <Button look="quiet" onClick={() => pick(null)}>
            Switch
          </Button>
          <Button onClick={() => run(() => api("PATCH", `/waiters/${me.id}`, { available: !me.available }))}>
            {me.available ? "Take a break" : "I'm back"}
          </Button>
        </>
      }
    >
      <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,26rem)_1fr]">
        <section className="space-y-3">
          <ErrorNote>{error}</ErrorNote>
          {!me.available && (
            <p className="rounded-lg bg-panel px-4 py-3 text-sm text-amber">
              You're on a break. New requests go to someone else.
            </p>
          )}
          <h2 className="text-lg font-bold">Your requests</h2>
          {mine.length === 0 && <p className="rounded-xl bg-panel p-5 text-muted">Nobody is waiting for you.</p>}
          {mine.map((a) => (
            <AlertCard key={a.id} alert={a} data={data} />
          ))}
          <ReadyDishes data={data} section={me.section} />
          {others.length > 0 && (
            <>
              <h2 className="pt-5 text-lg font-bold">Waiting on others</h2>
              {others.map((a) => (
                <AlertCard key={a.id} alert={a} data={data} />
              ))}
            </>
          )}
        </section>
        <section className="space-y-3">
          <h2 className="text-lg font-bold">Your tables</h2>
          <Floor data={data} tables={data.tables.filter((t) => t.section === me.section)} />
        </section>
      </div>
    </StaffShell>
  );
}

function ReadyDishes({ data, section }: { data: Snapshot; section: string }) {
  const { busy, error, run } = useAction();
  const tables = new Set(data.tables.filter((t) => t.section === section).map((t) => t.label));
  const ready = data.dishes.filter((d) => d.status === "ready" && tables.has(d.table));
  if (!ready.length) return null;
  return (
    <>
      <h2 className="pt-5 text-lg font-bold">Ready to serve</h2>
      <ErrorNote>{error}</ErrorNote>
      {ready.map((d) => (
        <div key={d.id} className="flex items-center gap-3 rounded-xl bg-panel p-4">
          <span className="text-lg font-bold">{d.table}</span>
          <span className="min-w-0">
            {d.qty} × {d.name}
          </span>
          <Button
            look="primary"
            className="ml-auto"
            disabled={busy}
            onClick={() => run(() => api("POST", `/dishes/${d.id}/delivered`))}
          >
            Delivered
          </Button>
        </div>
      ))}
    </>
  );
}

export function AlertCard({ alert: a, data }: { alert: ServiceAlert; data: Snapshot }) {
  const { busy, error, run } = useAction();
  const act = (action: string) => run(() => api("POST", `/alerts/${a.id}/${action}`));
  const decide = (order: number, action: string) => run(() => api("POST", `/orders/${order}/${action}`));
  const waiter = data.waiters.find((w) => w.id === a.waiter_id);
  const dishes = data.dishes.filter((d) => d.alert_id === a.id);
  const urgent = a.priority === "high" && a.status === "open";
  return (
    <article className={`space-y-3 rounded-xl border bg-panel p-4 ${urgent ? "border-coral" : "border-transparent"}`}>
      <div className="flex items-baseline gap-3">
        <span className="text-2xl font-bold">{a.table}</span>
        <span className="font-semibold">{ALERT_NAME[a.kind]}</span>
        <span className="ml-auto text-sm tabular-nums text-muted">{elapsed(a.created_at, data.server_time)}</span>
      </div>
      <p className="text-sm text-muted">
        {{ camera: "Seen by the camera, please check.", customer: "Sent from the table's phone page.", system: "" }[a.source]}{" "}
        {waiter ? `With ${waiter.name}.` : "No waiter available."}
        {a.escalation > 0 && (a.status === "open" || a.kind === "order_delay") && (
          <span className="font-semibold text-coral">
            {a.escalation === 2
              ? " Escalated to the manager."
              : a.kind === "order_delay"
                ? " Second reminder."
                : " Passed to a backup waiter."}
          </span>
        )}
      </p>
      {dishes.length > 0 && (
        <ul className="space-y-1">
          {dishes.map((d) => (
            <li key={d.id}>
              {d.qty} × {d.name}
              {d.note && <span className="text-sm text-amber"> ({d.note})</span>}
              {a.kind === "order_delay" && d.due_at && (
                <span className="block text-sm text-coral">
                  {due(d.due_at, data.server_time)}.{" "}
                  {d.revised_due_at ? `Kitchen says ${due(d.revised_due_at, data.server_time)}.` : "Check with the kitchen, then tell the guests."}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-2">
        {a.kind === "new_order" && dishes[0] ? (
          <>
            <Button look="primary" disabled={busy} onClick={() => decide(dishes[0].order_id, "confirm")}>
              Send to kitchen
            </Button>
            <Button disabled={busy} onClick={() => decide(dishes[0].order_id, "reject")}>
              Reject
            </Button>
          </>
        ) : a.kind === "order_delay" && dishes[0] ? (
          <>
            {a.status === "open" && (
              <Button look="primary" disabled={busy} onClick={() => act("acknowledge")}>
                Acknowledge
              </Button>
            )}
            <Button
              look={a.status === "open" ? "plain" : "primary"}
              disabled={busy}
              onClick={() => run(() => api("POST", `/dishes/${dishes[0].id}/delivered`))}
            >
              Delivered
            </Button>
          </>
        ) : a.status === "open" ? (
          <Button look="primary" disabled={busy} onClick={() => act("acknowledge")}>
            Acknowledge
          </Button>
        ) : (
          <Button look="primary" disabled={busy} onClick={() => act("resolve")}>
            Done
          </Button>
        )}
        {a.source === "camera" && (
          <Button disabled={busy} onClick={() => act("false_alarm")}>
            Not a request
          </Button>
        )}
      </div>
      <ErrorNote>{error}</ErrorNote>
    </article>
  );
}
