import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CategoryLeague, LiveInputs } from "../types";
import { COUNT, benchSlot, buildRows, fetchFeed, simFuture, simulate, type Feed, type Row } from "../live";
import { Card, ProbBar, SectionTitle, StatusBadge, WinRing, pct, shortDay } from "./ui";

const POLL_MS = 20_000;
const fmt = (c: string, v: number, d = 0) => (c.includes("%") ? v.toFixed(3).replace(/^0/, "") : v.toFixed(d));

export function Live({ d }: { d: CategoryLeague }) {
  if (!d.live)
    return <p className="mt-16 px-6 text-center text-sm text-muted">Live scoring starts after the next data update. Tap ↻ to run one.</p>;
  return <LiveMatchup d={d} inp={d.live} />;
}

/** Polls ESPN while the tab is visible. */
function useFeed(inp: LiveInputs) {
  const [feed, setFeed] = useState<Feed | null>(null);
  const [at, setAt] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);
  const last = useRef<Feed | null>(null);
  const busy = useRef(false);
  const teams = useMemo(() => new Set([...inp.me, ...inp.opp].map((p) => p.team.toUpperCase())), [inp]);

  const pull = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      const f = await fetchFeed(inp.date, teams, last.current);
      last.current = f;
      setFeed(f);
      setAt(Date.now());
      setFailed(false);
    } catch {
      setFailed(true); // keep showing the last good numbers
    } finally {
      busy.current = false;
    }
  }, [inp.date, teams]);

  useEffect(() => {
    pull();
    const done = () => !!last.current?.games.length && last.current.games.every((g) => g.state === "post" || g.state === "off");
    const id = window.setInterval(() => !document.hidden && !done() && pull(), POLL_MS);
    const vis = () => !document.hidden && pull();
    document.addEventListener("visibilitychange", vis);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", vis);
    };
  }, [pull]);
  return { feed, at, failed, pull };
}

type Pt = [number, number]; // [ms, P(win)]
function loadTrend(key: string): Pt[] {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "[]");
  } catch {
    return [];
  }
}

function LiveMatchup({ d, inp }: { d: CategoryLeague; inp: LiveInputs }) {
  const { feed, at, failed, pull } = useFeed(inp);
  const [flip, setFlip] = useState<Set<number>>(new Set()); // what-if: lineup slots reversed
  const fut = useMemo(() => ({ me: simFuture(inp.me), opp: simFuture(inp.opp) }), [inp]);
  const rows = useMemo(() => (feed ? { me: buildRows(inp.me, feed), opp: buildRows(inp.opp, feed) } : null), [feed, inp]);
  const benched = useMemo(() => new Set([...inp.me, ...inp.opp].filter((p) => benchSlot(p.slot)).map((p) => p.id)), [inp]);
  const sit = useMemo(() => {
    const s = new Set(benched);
    flip.forEach((id) => (s.has(id) ? s.delete(id) : s.add(id)));
    return s;
  }, [benched, flip]);
  const base = useMemo(() => (rows ? simulate(inp, rows.me, rows.opp, fut, benched) : null), [rows, inp, fut, benched]);
  const res = useMemo(() => (rows && flip.size ? simulate(inp, rows.me, rows.opp, fut, sit) : base), [rows, inp, fut, sit, flip, base]);

  const key = `fd:live:${inp.date}`;
  const [trend, setTrend] = useState<Pt[]>(() => loadTrend(key));
  useEffect(() => {
    if (!base || !at) return;
    setTrend((t) => {
      if (t.length && at - t[t.length - 1][0] < 55_000) return t;
      const next = [...t, [at, base.win] as Pt].slice(-400);
      try {
        Object.keys(localStorage).filter((k) => k.startsWith("fd:live:") && k !== key).forEach((k) => localStorage.removeItem(k));
        localStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, [base, at, key]);

  if (!rows || !res || !base)
    return (
      <div className="mt-16 text-center text-sm text-muted">
        {failed ? "Couldn't reach ESPN's live scores." : "Getting live scores…"}
        {failed && <button onClick={pull} className="mx-auto mt-3 block rounded-xl bg-line/70 px-5 py-2.5 font-semibold text-fg">Try again</button>}
      </div>
    );

  const score = [0, 0, 0];
  d.cats.forEach((c, i) => {
    const diff = (res.me.now[i] - res.opp.now[i]) * (d.lower_is_better.includes(c) ? -1 : 1);
    score[Math.abs(diff) < 1e-9 ? 2 : diff > 0 ? 0 : 1]++;
  });
  const playing = (r: Row) => r.game?.state === "in" && r.left > 0;
  const anyLive = feed!.games.some((g) => g.state === "in");
  const toggle = (id: number) =>
    setFlip((s) => {
      const n = new Set(s);
      if (!n.delete(id)) n.add(id);
      return n;
    });
  const scraped = d.status?.scraped_at
    ? new Date(d.status.scraped_at).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })
    : "the last update";

  // Categories still in play, the ones that move the result most first.
  const swing = d.cats
    .map((c, i) => ({ c, i, p: res.pCat[i], w: res.ifWin[i], n: res.ifNot[i] }))
    .filter((x) => x.p > 0.03 && x.p < 0.97 && x.w != null && x.n != null && x.w - x.n > 0.05)
    .sort((a, b) => (b.w! - b.n!) * b.p * (1 - b.p) - (a.w! - a.n!) * a.p * (1 - a.p))
    .slice(0, 3);

  return (
    <>
      <div className="mb-3 flex items-center justify-between px-1 text-xs text-muted">
        <span className="flex items-center gap-1.5">
          <span className={`h-2 w-2 rounded-full ${failed ? "bg-warn" : anyLive ? "animate-pulse bg-up motion-reduce:animate-none" : "bg-line"}`} />
          {failed ? "ESPN not responding · " : anyLive ? "Live · " : ""}
          {at && new Date(at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", second: "2-digit" })}
        </span>
        <span>{shortDay(inp.date)} · lineups from {scraped}</span>
      </div>

      <Card className="p-4">
        <div className="text-lg font-semibold leading-tight">vs {d.opponent}</div>
        <div className="mt-4 flex items-center gap-5">
          <WinRing p={res.win} label="to win" />
          <div className="flex-1 space-y-2.5 text-sm">
            <Line k="Score now" v={`${score[0]}–${score[1]}${score[2] ? `–${score[2]}` : ""}`} />
            <Line k="Tie" v={pct(res.tie)} />
            <Line k="Lose" v={pct(res.loss)} />
            <Line k="Playing now" v={`${rows.me.filter((r) => playing(r) && !sit.has(r.p.id)).length} v ${rows.opp.filter((r) => playing(r) && !sit.has(r.p.id)).length}`} />
            <Line k="Yet to start" v={`${upcoming(rows.me, sit)} v ${upcoming(rows.opp, sit)}`} />
          </div>
        </div>
        {trend.length > 2 && <Trend pts={trend} />}
        {flip.size > 0 && (
          <div className="mt-4 flex items-center justify-between gap-3 rounded-xl bg-warn/10 px-3.5 py-2 text-sm ring-1 ring-warn/30">
            <span>
              What-if lineup: <b className="tabular-nums">{pct(res.win, 1)}</b> instead of <span className="tabular-nums">{pct(base.win, 1)}</span>
            </span>
            <button onClick={() => setFlip(new Set())} className="min-h-11 px-2 font-semibold text-accent">Reset</button>
          </div>
        )}
      </Card>

      {swing.length > 0 && (
        <>
          <SectionTitle aside="your chance to win the week">What decides it</SectionTitle>
          <Card className="divide-y divide-line">
            {swing.map((x) => (
              <div key={x.c} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
                <span className="font-semibold">{x.c}</span>
                <span className="text-right tabular-nums text-muted">
                  win it <b className="text-up">{pct(x.w!)}</b> · don't <b className="text-down">{pct(x.n!)}</b>
                </span>
              </div>
            ))}
          </Card>
        </>
      )}

      <SectionTitle aside="now · projected final · P(win)">Categories</SectionTitle>
      <Card className="divide-y divide-line">
        {d.cats.map((c, i) => {
          const low = d.lower_is_better.includes(c);
          const diff = (res.me.now[i] - res.opp.now[i]) * (low ? -1 : 1);
          return (
            <div key={c} className="grid grid-cols-[3.25rem_1fr_1fr_4.5rem] items-center gap-2 px-4 py-2.5 tabular-nums">
              <div className="text-sm font-semibold">{c}</div>
              <div className="text-xs">
                <span className={diff > 1e-9 ? "font-bold text-up" : diff < -1e-9 ? "font-bold text-down" : ""}>{fmt(c, res.me.now[i])}</span>{" "}
                <span className="text-muted">v {fmt(c, res.opp.now[i])}</span>
              </div>
              <div className="text-xs">
                {fmt(c, res.me.proj[i], c === "PTS" ? 0 : 1)} <span className="text-muted">v {fmt(c, res.opp.proj[i], c === "PTS" ? 0 : 1)}</span>
              </div>
              <div className="space-y-1 text-right">
                <div className="text-sm font-semibold">{pct(res.pCat[i])}</div>
                <ProbBar p={res.pCat[i]} />
              </div>
            </div>
          );
        })}
      </Card>

      <Players title="Your players" rows={rows.me} sit={sit} flip={flip} onToggle={toggle} />
      <Players title={d.opponent} rows={rows.opp} sit={sit} flip={flip} onToggle={toggle} />
      <p className="px-1 pt-3 text-xs text-muted">
        Scores come from ESPN every 20 seconds while this tab is open. Lineups and adds come from Yahoo at the last update, so tap ↻ after
        either team changes its lineup. Projected = stats so far plus each player's usual rate for the time left. Yahoo can correct stats
        later, so a very close category may still flip.
      </p>
    </>
  );
}

const upcoming = (rows: Row[], sit: Set<number>) => rows.filter((r) => r.game?.state === "pre" && r.left > 0 && !sit.has(r.p.id)).length;

function Line({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-muted">{k}</span>
      <span className="font-semibold tabular-nums">{v}</span>
    </div>
  );
}

function Trend({ pts }: { pts: Pt[] }) {
  const t0 = pts[0][0], span = Math.max(1, pts[pts.length - 1][0] - t0);
  const path = pts.map(([t, p], i) => `${i ? "L" : "M"}${(((t - t0) / span) * 300).toFixed(1)},${(46 - p * 44).toFixed(1)}`).join("");
  const time = (t: number) => new Date(t).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return (
    <div className="mt-4">
      <svg viewBox="0 0 300 48" preserveAspectRatio="none" className="h-12 w-full" role="img" aria-label="Win chance while you've had this open">
        <path d="M0,24H300" className="stroke-line" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />
        <path d={path} fill="none" className="stroke-accent" strokeWidth={2} vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
      </svg>
      <div className="mt-1 flex justify-between text-[11px] text-muted">
        <span>{time(t0)}</span>
        <span>win chance, dashed = 50%</span>
        <span>{time(pts[pts.length - 1][0])}</span>
      </div>
    </div>
  );
}

const COLS = ["FG", "FT", "3PTM", "PTS", "REB", "AST", "ST", "BLK", "TO"];
const at = (c: string) => COUNT.indexOf(c as (typeof COUNT)[number]);
const cell = (line: number[], c: string, dp: number) =>
  c === "FG" ? `${line[0].toFixed(dp)}/${line[1].toFixed(dp)}` : c === "FT" ? `${line[2].toFixed(dp)}/${line[3].toFixed(dp)}` : line[at(c)].toFixed(dp);

function Players({ title, rows, sit, flip, onToggle }: {
  title: string; rows: Row[]; sit: Set<number>; flip: Set<number>; onToggle: (id: number) => void;
}) {
  const order = { in: 0, pre: 1, post: 2, off: 3 };
  const mine = rows
    .filter((r) => r.game && (r.min > 0 || r.left > 0 || !benchSlot(r.p.slot)))
    .sort((a, b) => Number(sit.has(a.p.id)) - Number(sit.has(b.p.id)) || order[a.game!.state] - order[b.game!.state]);
  const counted = mine.filter((r) => !sit.has(r.p.id));
  const sum = (f: (r: Row) => number[] | null) => counted.reduce((t, r) => t.map((v, i) => v + (f(r)?.[i] ?? 0)), new Array(COUNT.length).fill(0) as number[]);
  return (
    <>
      <SectionTitle aside="so far, then projected">{title}</SectionTitle>
      <Card className="overflow-hidden">
        {!mine.length && <p className="px-4 py-3 text-sm text-muted">No games today.</p>}
        {mine.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full whitespace-nowrap text-right text-xs tabular-nums">
              <thead className="text-muted">
                <tr>
                  <th className="sticky left-0 bg-surface px-4 py-2 text-left font-medium">Player</th>
                  {COLS.map((c) => <th key={c} className="px-2 py-2 font-medium">{c}</th>)}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {mine.map((r) => {
                  const off = sit.has(r.p.id);
                  return (
                    <tr key={r.p.id} className={off ? "opacity-50" : ""}>
                      <td className="sticky left-0 bg-surface px-4 py-2 text-left">
                        <button onClick={() => onToggle(r.p.id)} aria-pressed={!off} className="block min-h-11 max-w-40 text-left">
                          <span className="flex items-center gap-1.5 text-sm font-semibold">
                            <span className="truncate">{r.p.name}</span>
                            <StatusBadge status={r.p.status} />
                          </span>
                          <span className="block whitespace-normal text-[11px] text-muted">
                            {off ? (flip.has(r.p.id) ? "Sat (what-if) · " : `${r.p.slot} · `) : flip.has(r.p.id) ? "Started (what-if) · " : ""}
                            {r.game!.label}
                          </span>
                        </button>
                      </td>
                      {COLS.map((c) => (
                        <td key={c} className="px-2 py-2 align-middle">
                          <div className="text-sm">{r.live ? cell(r.live, c, 0) : "–"}</div>
                          {r.left > 0 && <div className="text-accent">{cell(r.proj, c, 1)}</div>}
                        </td>
                      ))}
                    </tr>
                  );
                })}
                <tr className="font-semibold">
                  <td className="sticky left-0 bg-surface px-4 py-2.5 text-left text-sm">Today</td>
                  {COLS.map((c) => (
                    <td key={c} className="px-2 py-2.5">
                      <div className="text-sm">{cell(sum((r) => r.live), c, 0)}</div>
                      <div className="text-accent">{cell(sum((r) => r.proj), c, 1)}</div>
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {mine.length > 0 && <p className="px-1 pt-2 text-xs text-muted">Tap a player to see the odds with him sat or started.</p>}
    </>
  );
}
