import { useEffect, useState } from "react";

export type TableStatus = "ready" | "ordering" | "dining" | "finishing" | "billing" | "cleaning";
export type AlertKind = "hand_raise" | "assistance" | "water" | "bill";

export interface Table {
  id: number;
  label: string;
  code: string;
  capacity: number;
  section: string;
  status: TableStatus;
  status_since: string;
  people: number;
  free_in: number;
  held_for: string | null;
}

export interface QueueStatus {
  name: string;
  party_size: number;
  status: "waiting" | "called" | "seated" | "cancelled" | "no_show";
  ahead: number;
  wait_low: number;
  wait_high: number;
  table: string | null;
  joined_at: string;
  called_at: string | null;
}

export interface ServiceAlert {
  id: number;
  table: string;
  kind: AlertKind;
  source: "camera" | "customer";
  priority: "high" | "normal";
  status: "open" | "acknowledged";
  waiter_id: number | null;
  escalation: 0 | 1 | 2;
  confidence: number | null;
  created_at: string;
}

export interface Waiter {
  id: number;
  name: string;
  section: string;
  available: boolean;
}

export interface Snapshot {
  server_time: string;
  tables: Table[];
  queue: (QueueStatus & { token: string; hold_expired: boolean })[];
  alerts: ServiceAlert[];
  waiters: Waiter[];
  cameras: { id: string; online: boolean }[];
  metrics: {
    occupied: number;
    tables: number;
    visits_today: number;
    avg_visit_min: number | null;
    median_response_s: number | null;
    alerts_today: number;
    camera_alerts_judged: number;
    camera_alerts_false: number;
  };
}

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

export async function api<T = unknown>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("No connection. Check the network and try again.", 0);
  }
  if (!r.ok) {
    const detail = (await r.json().catch(() => null))?.detail;
    throw new ApiError(typeof detail === "string" ? detail : "That did not work. Please try again.", r.status);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}

/** Live restaurant state. Reconnects by itself and says when it is stale. */
export function useLive() {
  const [data, setData] = useState<Snapshot | null>(null);
  const [online, setOnline] = useState(true);
  useEffect(() => {
    let ws: WebSocket;
    let retry: number;
    let closed = false;
    const connect = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
      ws.onmessage = (e) => {
        setData(JSON.parse(e.data));
        setOnline(true);
      };
      ws.onclose = () => {
        if (closed) return;
        setOnline(false);
        retry = window.setTimeout(connect, 1500);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      ws.close();
    };
  }, []);
  return { data, online };
}

/** Repeats a request every few seconds, for customer pages. */
export function usePoll<T>(path: string | null, everyMs = 3000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    if (!path) return;
    let live = true;
    const load = () =>
      api<T>("GET", path).then(
        (d) => live && (setData(d), setError(null)),
        (e) => live && setError(e),
      );
    load();
    const id = setInterval(load, everyMs);
    return () => {
      live = false;
      clearInterval(id);
    };
  }, [path, everyMs, turn]);
  return { data, error, refresh: () => setTurn((n) => n + 1) };
}
