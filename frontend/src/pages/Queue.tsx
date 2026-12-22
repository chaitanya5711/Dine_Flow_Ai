import { useState, type FormEvent } from "react";
import { api, usePoll, type QueueStatus } from "../api";
import { Button, ErrorNote, Logo, useAction } from "../ui";

const KEY = "dineflow-queue-token";

export default function Queue() {
  const [token, setToken] = useState(() => localStorage.getItem(KEY));
  const keep = (t: string | null) => {
    if (t) localStorage.setItem(KEY, t);
    else localStorage.removeItem(KEY);
    setToken(t);
  };
  return (
    <main className="mx-auto max-w-md px-5 py-8">
      <Logo />
      {token ? <Place token={token} onDone={() => keep(null)} /> : <Join onJoined={keep} />}
    </main>
  );
}

function Join({ onJoined }: { onJoined: (token: string) => void }) {
  const [name, setName] = useState("");
  const [size, setSize] = useState(2);
  const { busy, error, run } = useAction();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    run(async () => onJoined((await api<{ token: string }>("POST", "/queue", { name, party_size: size })).token));
  };
  return (
    <form onSubmit={submit} className="mt-10 space-y-7">
      <h1 className="text-3xl font-bold">Join the queue</h1>
      <label className="block">
        <span className="text-sm font-semibold">Name for the table</span>
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
          maxLength={40}
          autoComplete="given-name"
          className="mt-2 h-12 w-full rounded-lg border border-line bg-panel px-4"
        />
      </label>
      <div>
        <span id="size" className="text-sm font-semibold">
          How many people?
        </span>
        <div role="group" aria-labelledby="size" className="mt-2 flex items-center gap-4">
          <Button type="button" aria-label="One fewer" disabled={size <= 1} onClick={() => setSize(size - 1)}>
            −
          </Button>
          <output className="w-12 text-center text-3xl font-bold tabular-nums">{size}</output>
          <Button type="button" aria-label="One more" disabled={size >= 50} onClick={() => setSize(size + 1)}>
            +
          </Button>
        </div>
      </div>
      <ErrorNote>{error}</ErrorNote>
      <Button look="primary" className="w-full" disabled={busy}>
        Join the queue
      </Button>
    </form>
  );
}

function Place({ token, onDone }: { token: string; onDone: () => void }) {
  const { data, error } = usePoll<QueueStatus>(`/queue/${token}`);
  const { busy, error: failed, run } = useAction();
  if (error?.status === 404)
    return (
      <div className="mt-10 space-y-6">
        <h1 className="text-3xl font-bold">This place in the queue no longer exists</h1>
        <Button look="primary" onClick={onDone}>
          Join again
        </Button>
      </div>
    );
  if (!data) return <div className="mt-10">{error ? <ErrorNote>{error.message}</ErrorNote> : "Loading…"}</div>;

  const leave = (
    <Button
      look="quiet"
      className="w-full"
      disabled={busy}
      onClick={() => run(async () => (await api("DELETE", `/queue/${token}`), onDone()))}
    >
      Leave the queue
    </Button>
  );
  return (
    <div className="mt-10 space-y-8" aria-live="polite">
      {data.status === "waiting" && (
        <>
          <div>
            <h1 className="text-xl font-bold">You're in the queue, {data.name}</h1>
            <p className="mt-8 text-6xl font-bold tabular-nums text-amber">
              {data.wait_low}–{data.wait_high}
            </p>
            <p className="mt-2 text-muted">minutes, estimated</p>
          </div>
          <p className="rounded-xl bg-panel p-5">
            {data.ahead === 0
              ? "You're next for a table that fits your group."
              : `${data.ahead} ${data.ahead === 1 ? "group is" : "groups are"} ahead of you.`}
            <span className="mt-1 block text-sm text-muted">Keep this page open. It updates by itself.</span>
          </p>
          {leave}
        </>
      )}
      {data.status === "called" && (
        <>
          <div className="rounded-2xl bg-mint p-7 text-ink">
            <h1 className="text-xl font-bold">Your table is ready</h1>
            <p className="mt-4 text-6xl font-bold">{data.table}</p>
            <p className="mt-4">Please go to the front desk, {data.name}.</p>
          </div>
          {leave}
        </>
      )}
      {!["waiting", "called"].includes(data.status) && (
        <>
          <h1 className="text-3xl font-bold">
            {data.status === "seated" ? `Enjoy your meal, ${data.name}` : "You're no longer in the queue"}
          </h1>
          <Button onClick={onDone}>Join the queue again</Button>
        </>
      )}
      <ErrorNote>{failed ?? error?.message}</ErrorNote>
    </div>
  );
}
