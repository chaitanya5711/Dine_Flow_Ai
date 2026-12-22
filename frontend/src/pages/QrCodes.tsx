import QRCode from "qrcode";
import { useEffect, useState } from "react";
import { api, type Snapshot, type Table } from "../api";
import { Button, ErrorNote, Logo } from "../ui";

export default function QrCodes() {
  const [codes, setCodes] = useState<(Table & { url: string; image: string })[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<Snapshot>("GET", "/state")
      .then((s) =>
        Promise.all(
          s.tables.map(async (t) => {
            const url = `${location.origin}/t/${t.code}`;
            return { ...t, url, image: await QRCode.toDataURL(url, { width: 320, margin: 1 }) };
          }),
        ),
      )
      .then(setCodes, (e) => setError(e.message));
  }, []);
  const local = ["localhost", "127.0.0.1"].includes(location.hostname);
  return (
    <main className="mx-auto max-w-5xl px-5 py-8">
      <div className="print:hidden">
        <Logo />
        <div className="my-8 flex flex-wrap items-center gap-4">
          <h1 className="text-3xl font-bold">Table QR codes</h1>
          <Button look="primary" className="ml-auto" onClick={() => print()}>
            Print
          </Button>
        </div>
        {local && (
          <p className="mb-6 rounded-lg bg-panel px-4 py-3 text-sm text-amber">
            These codes only open on this computer. To use phones, start with HOST=0.0.0.0 and open this page through the
            computer's network address.
          </p>
        )}
        <ErrorNote>{error}</ErrorNote>
      </div>
      <ul className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {codes.map((t) => (
          <li key={t.id} className="break-inside-avoid rounded-xl bg-white p-4 text-center text-ink">
            <a href={t.url}>
              <img src={t.image} alt={`QR code for table ${t.label}`} className="w-full" />
              <span className="mt-2 block text-lg font-bold">{t.label}</span>
            </a>
          </li>
        ))}
      </ul>
    </main>
  );
}
