import { useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { BillPanel } from "./BillPanel";
import { api, type AlertKind, type Snapshot, type Table, type TableStatus } from "./api";

export const STATUS: Record<TableStatus, { name: string; tile: string; text: string }> = {
  ready: { name: "Ready", tile: "bg-[#1f4f42] border-[#2f7461]", text: "text-mint" },
  ordering: { name: "Ordering", tile: "bg-[#473a30] border-[#6b5540]", text: "text-amber" },
  dining: { name: "Dining", tile: "bg-[#473a30] border-[#6b5540]", text: "text-amber" },
  finishing: { name: "Finishing", tile: "bg-[#473a30] border-[#6b5540]", text: "text-amber" },
  billing: { name: "Billing", tile: "bg-[#473a30] border-[#6b5540]", text: "text-amber" },
  cleaning: { name: "Cleaning", tile: "bg-raised border-line", text: "text-muted" },
};

export const ALERT_NAME: Record<AlertKind, string> = {
  hand_raise: "Possible hand raise",
  assistance: "Guest asked for help",
  water: "Water requested",
  bill: "Bill requested",
  new_order: "New order",
  order_delay: "Dish is late",
  check_table: "Looks empty, bill still open",
};

export const rupees = (paise: number) =>
  (paise / 100).toLocaleString("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: paise % 100 ? 2 : 0,
  });

/** "in 4 min" or "2 min late" for a deadline. */
export function due(at: string, now: string) {
  const late = Date.parse(now) > Date.parse(at);
  return late ? `${elapsed(at, now)} late` : `in ${elapsed(now, at)}`;
}

export function elapsed(from: string, to: string) {
  const s = Math.max(0, Math.round((Date.parse(to) - Date.parse(from)) / 1000));
  if (s < 60) return `${s} sec`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

const STYLE = {
  primary: "bg-mint text-ink hover:brightness-110",
  plain: "border border-line bg-raised text-text hover:border-muted",
  quiet: "text-muted hover:text-text",
};

export function Button({
  look = "plain",
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { look?: keyof typeof STYLE }) {
  return (
    <button
      className={`min-h-11 rounded-lg px-4 text-sm font-semibold transition ${STYLE[look]} ${className}`}
      {...rest}
    />
  );
}

/** Runs an action once at a time and keeps its error message. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return children ? (
    <p role="alert" className="rounded-lg border border-coral/50 bg-coral/10 px-4 py-3 text-sm text-coral">
      {children}
    </p>
  ) : null;
}

export function Logo() {
  return (
    <Link to="/" className="text-sm font-bold tracking-wide text-mint">
      DineFlow AI
    </Link>
  );
}

export function StaffShell({
  title,
  online,
  right,
  children,
}: {
  title: string;
  online: boolean;
  right?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto max-w-7xl px-4 pb-16 sm:px-6">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-3 py-5">
        <Logo />
        <h1 className="text-xl font-bold">{title}</h1>
        <div className="ml-auto flex items-center gap-3">{right}</div>
      </header>
      {!online && (
        <div className="mb-4">
          <ErrorNote>Connection lost. This screen may be out of date. Reconnecting…</ErrorNote>
        </div>
      )}
      {children}
    </div>
  );
}

/** The floor map. Pick a table to change its stage. */
export function Floor({ data, tables }: { data: Snapshot; tables: Table[] }) {
  const [openId, setOpenId] = useState<number | null>(null);
  const open = tables.find((t) => t.id === openId);
  const alerting = new Set(data.alerts.map((a) => a.table));
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
        {tables.map((t) => (
          <button
            key={t.id}
            onClick={() => setOpenId(t.id === openId ? null : t.id)}
            aria-pressed={t.id === openId}
            className={`flex flex-col rounded-xl border p-4 text-left transition hover:brightness-110 ${STATUS[t.status].tile} ${
              t.id === openId ? "ring-2 ring-text" : ""
            }`}
          >
            <span className="flex items-baseline justify-between">
              <span className="text-lg font-bold">{t.label}</span>
              <span className="text-xs text-muted">Seats {t.capacity}</span>
            </span>
            <span className={`mt-3 block text-sm font-semibold ${STATUS[t.status].text}`}>
              {t.held_for ? `Held for ${t.held_for}` : STATUS[t.status].name}
            </span>
            <span className="mt-1 block text-xs text-muted tabular-nums">
              {elapsed(t.status_since, data.server_time)}
              {t.people > 0 && `, ${t.people} seen`}
            </span>
            {alerting.has(t.label) && <span className="mt-2 block text-xs font-semibold text-coral">Needs service</span>}
          </button>
        ))}
      </div>
      {open && <TableControls table={open} />}
    </div>
  );
}

function TableControls({ table }: { table: Table }) {
  const { busy, error, run } = useAction();
  const set = (status: TableStatus) => run(() => api("POST", `/tables/${table.id}/status`, { status }));
  const options: [TableStatus, string][] =
    table.status === "ready"
      ? [["ordering", "Seat guests"]]
      : table.status === "cleaning"
        ? [["ready", "Mark clean and ready"]]
        : [
            ["ordering", "Ordering"],
            ["dining", "Dining"],
            ["finishing", "Finishing"],
            ["billing", "Billing"],
            ["cleaning", "Guests left"],
          ];
  return (
    <section aria-label={`Table ${table.label}`} className="space-y-3 rounded-xl bg-panel p-4">
      <h3 className="font-bold">Update {table.label}</h3>
      <div className="flex flex-wrap gap-2">
        {options.map(([status, name]) => (
          <Button
            key={status}
            look={options.length === 1 || status === table.status ? "primary" : "plain"}
            aria-current={status === table.status || undefined}
            disabled={busy}
            onClick={() => set(status)}
          >
            {name}
          </Button>
        ))}
      </div>
      <ErrorNote>{error}</ErrorNote>
      {table.session_id && <BillPanel key={table.session_id} session={table.session_id} />}
      {table.session_id && (
        <a href={`/t/${table.code}`} target="_blank" className="inline-block py-2 text-sm font-semibold text-mint">
          Order for this table
        </a>
      )}
    </section>
  );
}
