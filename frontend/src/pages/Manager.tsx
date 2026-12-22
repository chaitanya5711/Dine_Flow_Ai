import { BillPanel } from "../BillPanel";
import { api, useLive, usePoll, type MenuItem, type Snapshot } from "../api";
import { Button, ErrorNote, Floor, STATUS, StaffShell, elapsed, rupees, useAction } from "../ui";
import { AlertCard } from "./Waiter";

export default function Manager() {
  const { data, online } = useLive();
  if (!data) return <StaffShell title="Manager" online={online}>Loading…</StaffShell>;
  const m = data.metrics;
  const alerts = [...data.alerts].sort((a, b) => b.escalation - a.escalation || a.id - b.id);
  return (
    <StaffShell title="Manager" online={online} right={<Cameras data={data} />}>
      <dl className="mb-8 grid grid-cols-2 gap-x-6 gap-y-5 rounded-xl bg-panel p-5 sm:grid-cols-4">
        <Metric name="Tables in use" value={`${m.occupied} of ${m.tables}`} />
        <Metric name="Visits today" value={m.visits_today} />
        <Metric name="Average visit" value={m.avg_visit_min === null ? null : `${m.avg_visit_min} min`} />
        <Metric name="Typical response" value={m.median_response_s === null ? null : `${m.median_response_s} sec`} />
        <Metric name="Paid today" value={m.revenue_today ? rupees(m.revenue_today) : null} />
        <Metric name="Dishes served late" value={m.dishes_delivered ? `${m.dishes_late} of ${m.dishes_delivered}` : null} />
        <Metric
          name="Camera false alarms"
          value={m.camera_alerts_judged ? `${m.camera_alerts_false} of ${m.camera_alerts_judged}` : null}
        />
      </dl>
      <div className="grid items-start gap-8 lg:grid-cols-[1fr_minmax(0,24rem)]">
        <div className="space-y-8">
          <section className="space-y-3">
            <h2 className="text-lg font-bold">Floor</h2>
            <Floor data={data} tables={data.tables} />
          </section>
          <Forecast data={data} />
        </div>
        <div className="space-y-8">
          <section className="space-y-3">
            <h2 className="text-lg font-bold">Service requests</h2>
            {alerts.length === 0 && <p className="rounded-xl bg-panel p-5 text-muted">No open requests.</p>}
            {alerts.map((a) => (
              <AlertCard key={a.id} alert={a} data={data} />
            ))}
          </section>
          {data.unpaid.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-lg font-bold">Left without paying</h2>
              {data.unpaid.map((u) => (
                <div key={u.session_id} className="space-y-3 rounded-xl border border-coral bg-panel p-4">
                  <p>
                    <b>{u.table}</b>, {elapsed(u.ended_at, data.server_time)} ago
                  </p>
                  <BillPanel session={u.session_id} />
                </div>
              ))}
            </section>
          )}
          <QueueList data={data} />
          <Staff data={data} />
          <MenuList />
        </div>
      </div>
    </StaffShell>
  );
}

function Metric({ name, value }: { name: string; value: string | number | null }) {
  return (
    <div>
      <dt className="text-sm text-muted">{name}</dt>
      <dd className="mt-1 text-2xl font-bold tabular-nums">
        {value ?? <span className="text-base font-normal text-muted">No data yet</span>}
      </dd>
    </div>
  );
}

function Cameras({ data }: { data: Snapshot }) {
  if (!data.cameras.length) return <span className="text-sm text-muted">No camera connected</span>;
  return data.cameras.map((c) => (
    <span key={c.id} className={`text-sm ${c.online ? "text-mint" : "text-coral"}`}>
      {c.id}: {c.online ? "live" : "offline, update tables by hand"}
    </span>
  ));
}

function QueueList({ data }: { data: Snapshot }) {
  const { busy, error, run } = useAction();
  const act = (token: string, action: string) => run(() => api("POST", `/queue/${token}/${action}`));
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-bold">Queue</h2>
      <ErrorNote>{error}</ErrorNote>
      {data.queue.length === 0 && <p className="rounded-xl bg-panel p-5 text-muted">Nobody is waiting.</p>}
      <ul className="space-y-2">
        {data.queue.map((q) => (
          <li key={q.token} className="rounded-xl bg-panel p-4">
            <div className="flex items-baseline justify-between gap-3">
              <span className="min-w-0 truncate font-semibold">
                {q.name}, party of {q.party_size}
              </span>
              <span className={`shrink-0 text-sm tabular-nums ${q.table ? "text-mint" : "text-amber"}`}>
                {q.table ? `${q.table} ready` : `${q.wait_low}–${q.wait_high} min`}
              </span>
            </div>
            {q.hold_expired && <p className="mt-1 text-sm text-coral">Has not come to the desk yet.</p>}
            <div className="mt-3 flex gap-2">
              {q.table && (
                <Button look="primary" disabled={busy} onClick={() => act(q.token, "seat")}>
                  Seat at {q.table}
                </Button>
              )}
              <Button disabled={busy} onClick={() => act(q.token, "no_show")}>
                Remove
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Forecast({ data }: { data: Snapshot }) {
  const busy = data.tables.filter((t) => t.status !== "ready").sort((a, b) => a.free_in - b.free_in);
  if (!busy.length) return null;
  const longest = Math.max(...busy.map((t) => t.free_in), 1);
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-bold">Expected to free up</h2>
      <ul className="space-y-3 rounded-xl bg-panel p-5">
        {busy.map((t) => (
          <li key={t.id} className="grid grid-cols-[8.5rem_1fr_4rem] items-center gap-3 text-sm">
            <span>
              <b>{t.label}</b> {STATUS[t.status].name}
            </span>
            <span className="h-2.5 overflow-hidden rounded-full bg-raised">
              <span
                className={`block h-full rounded-full ${t.free_in <= 10 ? "bg-mint" : "bg-amber"}`}
                style={{ width: `${Math.max(3, (t.free_in / longest) * 100)}%` }}
              />
            </span>
            <span className="text-right tabular-nums">{t.free_in} min</span>
          </li>
        ))}
        <li className="pt-1 text-xs text-muted">Estimates from typical stage times, not yet from your own data.</li>
      </ul>
    </section>
  );
}

function Staff({ data }: { data: Snapshot }) {
  const { busy, error, run } = useAction();
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-bold">Staff</h2>
      <ErrorNote>{error}</ErrorNote>
      <ul className="divide-y divide-line rounded-xl bg-panel px-4">
        {data.waiters.map((w) => (
          <li key={w.id} className="flex items-center gap-3 py-3">
            <span className="font-semibold">{w.name}</span>
            <span className="text-sm text-muted">Section {w.section}</span>
            <Button
              className="ml-auto"
              disabled={busy}
              onClick={() => run(() => api("PATCH", `/waiters/${w.id}`, { available: !w.available }))}
            >
              {w.available ? "Set on break" : "Set available"}
            </Button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function MenuList() {
  const { data, refresh } = usePoll<MenuItem[]>("/menu", 15000);
  const { busy, error, run } = useAction();
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-bold">Menu</h2>
      <ErrorNote>{error}</ErrorNote>
      <ul className="max-h-96 divide-y divide-line overflow-y-auto rounded-xl bg-panel px-4">
        {data?.map((m) => (
          <li key={m.id} className="flex items-center gap-3 py-3">
            <span className={m.available ? "" : "text-muted line-through"}>
              {m.name}
              <span className="block text-sm text-muted">
                {rupees(m.price)}, {m.target_min} min
              </span>
            </span>
            <Button
              className="ml-auto shrink-0"
              disabled={busy}
              onClick={() => run(async () => (await api("PATCH", `/menu/${m.id}`, { available: !m.available }), refresh()))}
            >
              {m.available ? "Mark sold out" : "Put back"}
            </Button>
          </li>
        ))}
      </ul>
    </section>
  );
}
