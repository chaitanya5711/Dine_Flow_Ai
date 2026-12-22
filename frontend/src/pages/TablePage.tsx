import { useParams } from "react-router-dom";
import { api, usePoll, type AlertKind, type TableStatus } from "../api";
import { Button, ErrorNote, Logo, useAction } from "../ui";

const REQUESTS: [AlertKind, string][] = [
  ["assistance", "Call a waiter"],
  ["water", "Ask for water"],
  ["bill", "Ask for the bill"],
];

interface Info {
  label: string;
  status: TableStatus;
  requests: Partial<Record<AlertKind, "open" | "acknowledged">>;
}

export default function TablePage() {
  const { code } = useParams();
  const { data, error, refresh } = usePoll<Info>(`/t/${code}`);
  const { busy, error: failed, run } = useAction();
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
    <main className="mx-auto max-w-md px-5 py-8">
      <Logo />
      <h1 className="mt-10 text-3xl font-bold">Table {data.label}</h1>
      <p className="mt-2 text-muted">
        {inUse ? "What can we do for you?" : "This table is not in use yet. Please ask a member of staff."}
      </p>
      <div className="mt-8 space-y-3" aria-live="polite">
        {inUse &&
          REQUESTS.map(([kind, name]) => {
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
        <ErrorNote>{failed ?? error?.message}</ErrorNote>
      </div>
    </main>
  );
}
