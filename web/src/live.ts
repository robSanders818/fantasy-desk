// Live matchup scoring: ESPN box scores (readable from any page, refreshed every few seconds) on top of the
// pipeline's inputs (d.live), plus a simulation of everything still to be played.
import type { LiveInputs, LivePlayer } from "./types";

/** Counting stats in the pipeline's order. */
export const COUNT = ["FGM", "FGA", "FTM", "FTA", "3PTM", "PTS", "REB", "AST", "ST", "BLK", "TO"] as const;
const K = COUNT.length;
const ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba";
const TEAM: Record<string, string> = { GS: "GSW", NO: "NOP", NY: "NYK", SA: "SAS", UTAH: "UTA", WSH: "WAS" };
const ABBR: Record<string, string> = { PHO: "PHX", BRK: "BKN", CHO: "CHA" };
const yTeam = (t: string) => { const u = t.toUpperCase(); return ABBR[u] ?? TEAM[u] ?? u; };

export interface Game {
  id: string;
  state: "pre" | "in" | "post" | "off"; // off = postponed or canceled
  left: number; // share of 48 minutes still to play
  label: string;
  teams: string[];
}
export interface Box { line: number[]; min: number; out: boolean }
export interface Feed { games: Game[]; box: Record<string, Record<string, Box>> } // box: team -> normalized name -> line

export interface Row {
  p: LivePlayer;
  game: Game | null;
  live: number[] | null; // null until he appears in the box score
  min: number;
  left: number; // share of a normal game still expected from him
  proj: number[];
}
export interface SideSim { now: number[]; proj: number[] }
export interface Result {
  me: SideSim; opp: SideSim;
  win: number; tie: number; loss: number;
  pCat: number[]; tieCat: number[];
  /** P(win the week) when you win / don't win each category (null when that never happens in the sim). */
  ifWin: (number | null)[]; ifNot: (number | null)[];
}

export const norm = (s: string) =>
  s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z ]/g, "").replace(/\b(jr|sr|ii|iii|iv)\b/g, "").replace(/\s+/g, " ").trim();

/** Share of regulation left; in overtime, what's left of that period. */
export function timeLeft(state: string, period: number, clock: number): number {
  if (state === "pre") return 1;
  if (state !== "in") return 0;
  return Math.max(0, Math.min(1, ((period <= 4 ? (4 - period) * 720 : 0) + clock) / 2880));
}

async function getJson(url: string) {
  const r = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(12_000) });
  if (!r.ok) throw new Error(`ESPN ${r.status}`);
  return r.json();
}

export function parseGames(sb: any): Game[] {
  return (sb.events ?? []).map((e: any) => {
    const st = e.status, t = st.type;
    const off = /POSTPONED|CANCELED|SUSPENDED/.test(t.name);
    const cs = e.competitions[0].competitors as any[];
    const away = cs.find((c) => c.homeAway === "away") ?? cs[0], home = cs.find((c) => c.homeAway === "home") ?? cs[1];
    const a = yTeam(away.team.abbreviation), h = yTeam(home.team.abbreviation);
    const label =
      t.state === "pre" && !off
        ? `${a} @ ${h} · ${new Date(e.date).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`
        : `${a} ${away.score} @ ${h} ${home.score} · ${t.shortDetail}`;
    return { id: e.id, state: off ? "off" : t.state, left: off ? 0 : timeLeft(t.state, st.period, st.clock ?? 0), label, teams: [a, h] };
  });
}

export function parseBox(summary: any): Record<string, Record<string, Box>> {
  const out: Record<string, Record<string, Box>> = {};
  for (const t of summary.boxscore?.players ?? []) {
    const s = t.statistics?.[0];
    if (!s) continue;
    const keys: string[] = s.names ?? s.labels;
    const team: Record<string, Box> = (out[yTeam(t.team.abbreviation)] = {});
    for (const a of s.athletes ?? []) {
      const v = (k: string) => a.stats?.[keys.indexOf(k)] ?? "0";
      const n = (k: string) => Number(v(k)) || 0;
      const pair = (k: string) => v(k).split("-").map((x: string) => Number(x) || 0);
      const [fgm, fga = 0] = pair("FG"), [ftm, fta = 0] = pair("FT");
      team[norm(a.athlete.displayName)] = {
        line: [fgm, fga, ftm, fta, pair("3PT")[0], n("PTS"), n("REB"), n("AST"), n("STL"), n("BLK"), n("TO")],
        min: n("MIN"),
        out: !!a.didNotPlay || !!a.ejected || n("PF") >= 6,
      };
    }
  }
  return out;
}

/** Scoreboard every call; a game's box score only while it's on, then once more after it ends. */
export async function fetchFeed(date: string, teams: Set<string>, prev: Feed | null): Promise<Feed> {
  const games = parseGames(await getJson(`${ESPN}/scoreboard?dates=${date.replaceAll("-", "")}`));
  const box = { ...(prev?.box ?? {}) };
  const need = games.filter((g) => {
    if (!g.teams.some((t) => teams.has(t))) return false;
    if (g.state === "in") return true;
    return g.state === "post" && !(prev?.games.find((x) => x.id === g.id)?.state === "post" && g.teams.every((t) => box[t]));
  });
  const got = await Promise.all(need.map((g) => getJson(`${ESPN}/summary?event=${g.id}`)));
  got.forEach((s) => Object.assign(box, parseBox(s)));
  return { games, box };
}

const OUT = new Set(["O", "IL", "INJ", "OFS", "SUSP", "NA"]);
export const benchSlot = (slot: string) => slot === "BN" || slot === "IL" || slot === "IL+";

function findBox(team: Record<string, Box> | undefined, name: string): Box | null {
  if (!team) return null;
  const n = norm(name);
  if (team[n]) return team[n];
  // Nickname or spelling difference: same last name and first initial, if only one fits.
  const last = n.split(" ").slice(1).join(" ");
  const hits = Object.keys(team).filter((k) => k[0] === n[0] && k.split(" ").slice(1).join(" ") === last);
  return last && hits.length === 1 ? team[hits[0]] : null;
}

export function buildRows(players: LivePlayer[], feed: Feed): Row[] {
  return players.map((p) => {
    const game = feed.games.find((g) => g.teams.includes(yTeam(p.team))) ?? null;
    const b = game && game.state !== "pre" ? findBox(feed.box[yTeam(p.team)], p.name) : null;
    let left = game ? game.left : 0;
    if (game?.state === "pre") left *= OUT.has(p.status) ? 0 : p.status ? 0.75 : 0.97; // chance he plays at all
    else if (b?.out || (!b?.min && OUT.has(p.status))) left = 0;
    else if (game?.state === "in" && !b?.min && left < 0.5) left = 0; // hasn't played by halftime
    const live = b?.line ?? null;
    return { p, game, live, min: b?.min ?? 0, left, proj: p.pg.map((r, i) => (live?.[i] ?? 0) + r * left) };
  });
}

// ---------- simulation ----------
const N = 4000;

function rng(seed: number) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const normal = (u: () => number) => Math.sqrt(-2 * Math.log(1 - u())) * Math.cos(2 * Math.PI * u());
function poisson(m: number, u: () => number) {
  if (m <= 0) return 0;
  const l = Math.exp(-m);
  let k = 0, p = u();
  while (p > l) { k++; p *= u(); }
  return k;
}
function binomial(n: number, p: number, u: () => number) {
  let k = 0;
  for (let i = 0; i < n; i++) if (u() < p) k++;
  return k;
}

/** Adds one (partial) game for a player to every simulated total. `play` = chance he plays, `share` = of a full game. */
function addGame(tot: Float64Array, pg: number[], share: number, play: number, seed: number) {
  if (share <= 0 || play <= 0) return;
  const u = rng(seed);
  const ratio = (a: number, b: number) => (b > 0 ? Math.min(1, a / b) : 0);
  const fg = ratio(pg[0], pg[1]), ft = ratio(pg[2], pg[3]), three = ratio(pg[4], pg[0]);
  for (let s = 0; s < N; s++) {
    if (u() >= play) continue;
    const m = share * Math.min(1.6, Math.max(0.2, 1 + 0.18 * normal(u))); // minutes swing
    const o = s * K;
    const fga = poisson(pg[1] * m, u), fgm = binomial(fga, fg, u), tpm = binomial(fgm, three, u);
    const fta = poisson(pg[3] * m, u), ftm = binomial(fta, ft, u);
    tot[o] += fgm; tot[o + 1] += fga; tot[o + 2] += ftm; tot[o + 3] += fta; tot[o + 4] += tpm;
    tot[o + 5] += 2 * fgm + tpm + ftm;
    for (let i = 6; i < K; i++) tot[o + i] += poisson(pg[i] * m, u);
  }
}

/** Games on the days after today. They don't depend on tonight, so simulate them once per data load. */
export function simFuture(players: LivePlayer[]): Float64Array {
  const tot = new Float64Array(N * K);
  for (const p of players) {
    const g = Math.ceil(p.fut - 1e-6);
    for (let i = 0; i < g; i++) addGame(tot, p.pg, 1, p.fut / g, p.id * 31 + i + 1);
  }
  return tot;
}

/** [FGM, FGA, ...] -> the nine categories, in d.cats order (FG%, FT%, 3PTM, PTS, REB, AST, ST, BLK, TO). */
export function toCats(t: ArrayLike<number>, o = 0): number[] {
  return [t[o + 1] ? t[o] / t[o + 1] : 0, t[o + 3] ? t[o + 2] / t[o + 3] : 0, t[o + 4], t[o + 5], t[o + 6], t[o + 7], t[o + 8], t[o + 9], t[o + 10]];
}

function simSide(before: number[], rows: Row[], future: Float64Array, sit: Set<number>) {
  const tot = Float64Array.from(future);
  const now = [...before];
  for (const r of rows) {
    if (sit.has(r.p.id)) continue;
    r.live?.forEach((v, i) => (now[i] += v));
    if (r.game?.state === "pre") addGame(tot, r.p.pg, 1, r.left, r.p.id); // left = chance he plays
    else addGame(tot, r.p.pg, r.left, 1, r.p.id);
  }
  const mean = new Array(K).fill(0);
  for (let s = 0; s < N; s++) for (let i = 0; i < K; i++) { tot[s * K + i] += now[i]; mean[i] += tot[s * K + i] / N; }
  return { tot, now, mean };
}

/** `sit`: ids not counted today (bench, IL, or benched in a what-if). */
export function simulate(inp: LiveInputs, me: Row[], opp: Row[], fut: { me: Float64Array; opp: Float64Array }, sit: Set<number>): Result {
  const A = simSide(inp.before.me, me, fut.me, sit), B = simSide(inp.before.opp, opp, fut.opp, sit);
  const pCat = new Array(9).fill(0), tieCat = new Array(9).fill(0), both = new Array(9).fill(0);
  let win = 0, tie = 0;
  for (let s = 0; s < N; s++) {
    const a = toCats(A.tot, s * K), b = toCats(B.tot, s * K);
    let net = 0;
    const won: number[] = [];
    for (let c = 0; c < 9; c++) {
      let d = a[c] - b[c];
      if (c === 8) d = -d; // fewer turnovers wins
      if (Math.abs(d) < 1e-9) tieCat[c]++;
      else if (d > 0) { pCat[c]++; net++; won.push(c); } else net--;
    }
    if (net > 0) { win++; won.forEach((c) => both[c]++); } else if (net === 0) tie++;
  }
  return {
    me: { now: toCats(A.now), proj: toCats(A.mean) }, opp: { now: toCats(B.now), proj: toCats(B.mean) },
    win: win / N, tie: tie / N, loss: (N - win - tie) / N,
    pCat: pCat.map((x) => x / N), tieCat: tieCat.map((x) => x / N),
    ifWin: pCat.map((x, c) => (x ? both[c] / x : null)),
    ifNot: pCat.map((x, c) => (x < N ? (win - both[c]) / (N - x) : null)),
  };
}
