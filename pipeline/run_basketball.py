"""Daily basketball update: scrape Yahoo -> run the week planner -> write the league JSON.

    uv run pipeline/run_basketball.py                 # CI: $YAHOO_COOKIES, $FD_PASSPHRASE
    uv run --group local pipeline/run_basketball.py --local    # on the Mac: cookies from Brave

Writes pipeline/out/basketball.json (gitignored). scripts/encrypt.py turns it into the page's
data file. Logs only counts and timings -- never player or team data (public Actions logs).
"""
import argparse
import json
import re
import os
import subprocess
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent
BB = ROOT / "basketball"
OUT = ROOT / "out"
sys.path.insert(0, str(BB))
sys.path.insert(0, str(ROOT))
import cache as C  # noqa: E402
import records as R  # noqa: E402
import title as T  # noqa: E402
import yahoo as Y  # noqa: E402

SEASON_YEAR = 2026
SEASON_START = date(2026, 10, 20)
ADDS_PER_WEEK = 3
IL_SLOTS = 6
LONG_OUT = {"INJ", "OFS", "SUSP", "NA"}     # out all week
SHORT_OUT = {"O"}                           # Yahoo "Out": treat as out today only


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", s))


def espn_returns(rosters: list[dict]) -> dict[int, str]:
    """{player_id: expected return date} for rostered players ESPN lists out. Best effort: {} if ESPN is down."""
    try:
        d = requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries", timeout=30).json()
        when = {norm(i["athlete"]["displayName"]): i.get("details", {}).get("returnDate")
                for t in d["injuries"] for i in t["injuries"] if i.get("status") == "Out"}
    except Exception as ex:
        log(f"ESPN injuries unavailable ({type(ex).__name__}); using Yahoo statuses only")
        return {}
    return {r["player_id"]: when[norm(r["name"])] for r in rosters if when.get(norm(r["name"]))}


def write_psv(path: Path, rows: list[dict], cols: list[str]) -> None:
    with path.open("w") as f:
        f.write("|".join(cols) + "\n")
        for r in rows:
            f.write("|".join(str(r.get(c, "")).replace("|", "/") for c in cols) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--local", action="store_true", help="use Yahoo cookies from Brave instead of $YAHOO_COOKIES")
    ap.add_argument("--today", help="override today's date (YYYY-MM-DD, Eastern)")
    ap.add_argument("--backfill", type=int, default=3,
                    help="max missing past days to fetch this run (10 requests each); use a big number locally")
    a = ap.parse_args()
    t0 = time.time()
    (OUT / "basketball.error.json").unlink(missing_ok=True)
    OUT.mkdir(exist_ok=True)
    status = {"yahoo": "ok", "errors": []}

    if not (BB / "data" / "league").exists():
        subprocess.run([sys.executable, str(ROOT / "inputs.py"), "unpack", "basketball"], check=True)

    if a.local:
        import browser_cookie3
        y = Y.Yahoo([{"name": c.name, "value": c.value, "domain": c.domain, "path": c.path or "/", "expires": c.expires,
                    "secure": bool(c.secure)} for c in browser_cookie3.brave(domain_name="yahoo.com")])
    else:
        y = Y.Yahoo.from_env()

    today = date.fromisoformat(a.today) if a.today else datetime.now(ZoneInfo("America/New_York")).date()

    try:
        rosters = Y.rosters(y)
        log(f"rosters: {len(rosters)} players")
        fas = Y.free_agents(y)
        log(f"free agents: {len(fas)}")
        week_no, opp, standings, pairs_now = Y.league_home(y)
        teams = list(range(1, Y.N_TEAMS + 1))
        store = C.load("basketball")

        # Week dates as Yahoo states them (a week can be an extended two-week matchup); fetched once each.
        ends = store.setdefault("week_ends", {})
        for w in range(1, week_no + 1):
            if str(w) not in ends:
                e = Y.week_end(y, w, SEASON_YEAR)
                if e:
                    ends[str(w)] = e.isoformat()
        weeks = R.schedule(ends, week_no)
        wk_start, wk_end = weeks[week_no]
        played = [wk_start + timedelta(days=i) for i in range((today - wk_start).days)]

        # Daily active-lineup totals for every team: cached finished days, refetching yesterday
        # (stat corrections) and filling gaps a few days per run; today is always live.
        # A day only counts as final once it was saved after it ended; one saved while its games were
        # going (e.g. the last run before an outage) is fetched again. Days cached before this rule
        # existed count as final.
        final = set(store.setdefault("final", sorted(store["days"])))
        need, d = [], R.SEASON_START
        while d < today:
            have = store["days"].get(d.isoformat(), {})
            if len(have) < len(teams) or d == today - timedelta(days=1) or d.isoformat() not in final:
                need.append(d)
            d += timedelta(days=1)
        yesterday_only = [x for x in need if x == today - timedelta(days=1)]
        gaps = [x for x in need if x not in yesterday_only][-a.backfill:] if a.backfill else []
        for d in sorted(set(gaps + yesterday_only)):
            store["days"][d.isoformat()] = {str(t): Y.day_totals(y, t, d)[0] for t in teams}
            final.add(d.isoformat())             # d < today: its games are over
        store["final"] = sorted(final)
        today_tot, started_by = {}, {}
        my_games = {}
        slots = {Y.ME: {}, opp: {}}                # today's lineup slots, for the Live tab
        for t in teams:
            today_tot[t], started_by[t] = Y.day_totals(y, t, today, games=my_games if t == Y.ME else None,
                                                       slots=slots.get(t))
        store["pairs"][str(week_no)] = pairs_now
        for w in range(1, week_no):
            if str(w) not in store["pairs"]:
                store["pairs"][str(w)] = Y.matchup_pairs(y, w)
        # Matchups still to come, for the title odds (one request a week, then cached).
        ahead = store.setdefault("future_pairs", {})
        for w in range(week_no + 1, T.LAST_REGULAR_WEEK + 1):
            if str(w) not in ahead:
                p = Y.matchup_pairs(y, w)
                if sorted(t for q in p for t in q) == teams:
                    ahead[str(w)] = p
        missing = sum(1 for x in need if x not in gaps + yesterday_only)
        log(f"day totals: fetched {len(set(gaps + yesterday_only))} past day(s) + today; {missing} day(s) still missing")

        week_tot = R.period_totals(store["days"], wk_start, today - timedelta(days=1), teams)
        before = {t: week_tot[t] for t in (Y.ME, opp)}     # week to date, not counting today
        week_tot = {t: R.add(week_tot[t], today_tot[t]) for t in teams}
        bank_me, bank_opp = Y.fmt_banked(week_tot[Y.ME]), Y.fmt_banked(week_tot[opp])
        started_me, started_opp = started_by[Y.ME], started_by[opp]
        log(f"week {week_no}: {len(played)} finished day(s) + today ({len(started_me | started_opp)} players' games already started)")
        adds = Y.adds_status(y)              # Yahoo's own count; the transactions log is the fallback
        adds_used, adds_max = adds if adds else (Y.adds_this_week(y, wk_start, SEASON_YEAR), ADDS_PER_WEEK)
    except Y.SessionExpired:
        status["yahoo"] = "expired"
        log("Yahoo session expired -- re-run yahoo_session.py")
        (OUT / "status.json").write_text(json.dumps(status))
        sys.exit(2)
    log(f"Yahoo: {y.requests_made} requests in {time.time() - t0:.0f}s")

    season_dir = BB / "data" / "season"
    season_dir.mkdir(parents=True, exist_ok=True)
    stats_path, fa_path = season_dir / "stats_today.psv", season_dir / "fa_today.psv"
    rostered = {r["player_id"] for r in rosters}
    write_psv(stats_path, rosters, ["team_id", "slot", "player_id", "name", "team_pos", "status", "GP", "MPG",
                                    "FGMA", "FTMA", "3PTM", "PTS", "REB", "AST", "ST", "BLK", "TO"])
    write_psv(fa_path, [f for f in fas if f["player_id"] not in rostered and f["status"] not in LONG_OUT | SHORT_OUT],
              ["player_id", "name", "team_pos", "status", "avail", "cur", "ly"])

    # Yahoo "O" on a player still in an active/bench slot: out today, back after. IL slot or INJ: out all week.
    mine = [r for r in rosters if r["team_id"] == Y.ME]
    theirs = [r for r in rosters if r["team_id"] == opp]
    # ...and anyone whose game today has already started is counted in the live totals, not simulated again.
    started = started_me | started_opp
    out_days = [f"{r['player_id']}={today.isoformat()}" for r in mine + theirs
                if (r["status"] in SHORT_OUT and r["slot"] not in ("IL", "IL+"))
                or (r["player_id"] in started and r["status"] not in LONG_OUT and r["slot"] not in ("IL", "IL+"))]
    adds_left = max(adds_max - adds_used, 0)

    alerts = []
    il_used = sum(r["slot"] in ("IL", "IL+") for r in mine)
    for r in mine:
        if r["slot"] not in ("IL", "IL+") and r["status"] in LONG_OUT | SHORT_OUT and il_used < IL_SLOTS:
            alerts.append({"kind": "il", "text": f"Move {r['name']} to IL (listed {r['status']}) to open a roster spot."})
        if r["slot"] in ("IL", "IL+") and r["status"] not in LONG_OUT | SHORT_OUT | {"IL"}:
            alerts.append({"kind": "activate", "text": f"{r['name']} is no longer listed out -- activate him from IL."})
    if adds_left == 0:
        alerts.append({"kind": "info", "text": "No adds left this week -- free-agent values shown for planning only."})

    standings_path = season_dir / "standings.json"
    standings_path.write_text(json.dumps(standings))

    json_path = OUT / "basketball.json"
    cmd = [sys.executable, str(BB / "stream.py"), "--opp", str(opp),
           "--start", today.isoformat(), "--end", wk_end.isoformat(), "--first-add", today.isoformat(),
           "--adds", str(adds_left), "--stats", str(stats_path), "--fa", str(fa_path), "--json", str(json_path)]
    if bank_me and bank_opp:
        cmd += ["--banked", bank_me, bank_opp]
    if out_days:
        cmd += ["--out-days", *out_days]
    if started_me:
        cmd += ["--started", *map(str, sorted(started_me))]
    t1 = time.time()
    r = subprocess.run(cmd, cwd=BB, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        # The traceback can name players; keep only the exception type and the failing lines in the public log.
        last = (r.stderr.strip().splitlines() or ["?"])[-1].split(":")[0]
        where = re.findall(r'File ".*?([\w]+\.py)", line (\d+)', r.stderr)
        log(f"model failed: {last} at {' > '.join(f'{f}:{n}' for f, n in where[-3:]) or '?'}")
        sys.exit(1)
    log(f"model: {time.time() - t1:.0f}s")

    t2 = time.time()
    rank_path = OUT / "rankings.json"
    rank_path.unlink(missing_ok=True)
    ctx_path = season_dir / "context.json"
    ctx_path.write_text(json.dumps({
        "today": today.isoformat(), "week": week_no, "me": Y.ME, "returns": espn_returns(rosters),
        "my_week_p": json.loads(json_path.read_text())["current"]["p_win"],
        "pairs": {**{w: p for w, p in store["future_pairs"].items() if int(w) > week_no}, str(week_no): pairs_now}}))
    r = subprocess.run([sys.executable, str(BB / "rankings.py"), str(stats_path), str(standings_path), str(rank_path), str(ctx_path)],
                       cwd=BB, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        log(f"rankings failed: {(r.stderr.strip().splitlines() or ['?'])[-1].split(':')[0]}")
        status["errors"].append("rankings")
    else:
        log(f"rankings: {time.time() - t2:.0f}s")

    # Category records: this week vs every team (live), and the season so far.
    names = {r["team_id"]: r["team"] for r in standings} or {t: str(t) for t in teams}
    live_days = {**store["days"], today.isoformat(): {str(t): v for t, v in today_tot.items()}}
    C.save("basketball", store)

    d = json.loads(json_path.read_text())
    d["this_week_vs"] = R.this_week(week_tot, Y.ME, opp, names)
    d["season"] = R.season(live_days, store["pairs"], today, names, weeks)
    d["history"] = R.history(store["days"], store["pairs"], today, names, Y.ME, weeks)
    ranked = json.loads(rank_path.read_text()) if rank_path.exists() and r.returncode == 0 else {"rows": [], "playoff_values": {}}
    d["rankings"] = ranked["rows"]
    for p in d["roster"]:
        v = ranked["playoff_values"].get(str(p["id"]))
        if v:
            p["playoff_value"], p["playoff_healthy"] = v
    d["my_team_id"] = Y.ME
    lu = d.get("lineup_today")
    if lu:
        for k in ("starters", "bench", "locked", "out"):
            for r in lu.get(k, []):
                r["game"] = my_games.get(r["id"], "")
    d["week"] = {"number": week_no, "start": wk_start.isoformat(), "end": wk_end.isoformat(), "sim_from": today.isoformat(),
                 "days": (wk_end - wk_start).days + 1}
    # Everything the page needs to score today live from ESPN box scores (web/src/live.ts).
    rates = d.pop("live_rates", {})
    side = lambda t: [{"id": r["player_id"], "name": r["name"], "team": r["team_pos"].split(" - ")[0], "status": r["status"],
                       "slot": slots[t].get(r["player_id"], r["slot"]), **rates[str(r["player_id"])]}
                      for r in rosters if r["team_id"] == t and str(r["player_id"]) in rates]
    d["live"] = {"date": today.isoformat(), "before": {"me": list(before[Y.ME]), "opp": list(before[opp])},
                 "me": side(Y.ME), "opp": side(opp)}
    d["adds_used"] = adds_used
    d["alerts"] = alerts
    d["status"] = {**status, "scraped_at": datetime.now(ZoneInfo("America/New_York")).isoformat(timespec="minutes"),
                   "login_expires": Y.login_expires(y.cookies),
                   "days_banked": len(played), "live_today": len(started)}
    json_path.write_text(json.dumps(d, ensure_ascii=False))
    log(f"done in {time.time() - t0:.0f}s")


def _fail(reason: str) -> None:
    OUT.mkdir(exist_ok=True)
    (OUT / "basketball.error.json").write_text(json.dumps({"reason": reason}))


if __name__ == "__main__":
    try:
        main()
    except Y.SessionExpired:
        _fail("yahoo_session_expired")
        log("Yahoo session expired -- re-run yahoo_session.py")
        sys.exit(2)
    except SystemExit as e:
        if e.code not in (0, None):
            _fail("yahoo_session_expired" if e.code == 2 else "failed")
        raise
    except Exception:
        _fail("failed")
        raise
