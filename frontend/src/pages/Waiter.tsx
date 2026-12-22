import { useEffect, useState } from "react";
import { api, useLive, type ServiceAlert, type Snapshot } from "../api";
import { ALERT_NAME, Button, ErrorNote, Floor, StaffShell, elapsed, useAction } from "../ui";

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

export function AlertCard({ alert: a, data }: { alert: ServiceAlert; data: Snapshot }) {
  const { busy, error, run } = useAction();
  const act = (action: string) => run(() => api("POST", `/alerts/${a.id}/${action}`));
  const waiter = data.waiters.find((w) => w.id === a.waiter_id);
  const urgent = a.priority === "high" && a.status === "open";
  return (
    <article className={`space-y-3 rounded-xl border bg-panel p-4 ${urgent ? "border-coral" : "border-transparent"}`}>
      <div className="flex items-baseline gap-3">
        <span className="text-2xl font-bold">{a.table}</span>
        <span className="font-semibold">{ALERT_NAME[a.kind]}</span>
        <span className="ml-auto text-sm tabular-nums text-muted">{elapsed(a.created_at, data.server_time)}</span>
      </div>
      <p className="text-sm text-muted">
        {a.source === "camera" ? "Seen by the camera, please check." : "Sent from the table's phone page."}{" "}
        {waiter ? `With ${waiter.name}.` : "No waiter available."}
        {a.escalation > 0 && a.status === "open" && (
          <span className="font-semibold text-coral">
            {a.escalation === 2 ? " Escalated to the manager." : " Passed to a backup waiter."}
          </span>
        )}
      </p>
      <div className="flex flex-wrap gap-2">
        {a.status === "open" ? (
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
