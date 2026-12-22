import { Link } from "react-router-dom";

const SCREENS = [
  ["/queue", "Join the queue", "Guests see their place, a wait range and when the table is ready."],
  ["/waiter", "Waiter", "Service requests for your section and the tables you look after."],
  ["/kitchen", "Kitchen", "Every confirmed dish with its own deadline, most urgent first."],
  ["/manager", "Manager", "The whole floor, the queue, escalations and today's numbers."],
  ["/qr", "Table QR codes", "Print one per table so guests can order and call for help from their phone."],
];

export default function Home() {
  return (
    <main className="mx-auto max-w-3xl px-5 py-14 sm:py-24">
      <h1 className="text-4xl font-bold sm:text-5xl">DineFlow AI</h1>
      <p className="mt-4 text-lg text-amber">Less waiting. Better service. Smarter operations.</p>
      <nav className="mt-10 grid gap-3 sm:grid-cols-2">
        {SCREENS.map(([to, name, text]) => (
          <Link key={to} to={to} className="rounded-xl bg-panel p-5 transition hover:bg-raised">
            <span className="text-lg font-bold">{name}</span>
            <span className="mt-2 block text-sm leading-relaxed text-muted">{text}</span>
          </Link>
        ))}
      </nav>
    </main>
  );
}
