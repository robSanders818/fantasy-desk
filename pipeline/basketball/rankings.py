"""Power rankings: each team's projected weekly win% and category win% against the rest of the league.

Rest-of-season per-game rates come from season.setup (last season as the prior, 2026-27 games at 2x
recency), with current rosters. Players listed out don't count until they're expected back, and players
who hurt a team sit (title.py). A team's weekly totals come from the daily-lineup simulation over the
rest of the schedule; P(win a category) vs each opponent uses last season's week-to-week spread, and
P(win the week) = P(win 5+ of 9). Also: playoff, bye and title odds, and what each of your players adds
in a playoff week.

    python rankings.py STATS_PSV STANDINGS_JSON OUT_JSON [CONTEXT_JSON]

CONTEXT_JSON: {today, week, me, my_week_p, pairs: {week: [[a, b]]}, returns: {player_id: date}}
"""
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import CATS  # noqa: E402
import title as T  # noqa: E402
from season import make_engine, setup  # noqa: E402


def main(stats: str, standings: str, out: str, context: str | None = None) -> None:
    ctx = json.loads(Path(context).read_text()) if context else {}
    today = ctx.get("today") or date.today().isoformat()
    e = make_engine()
    usual = dict(e.sim.p_active)               # games-played rates before this season's absences
    e, s = setup(stats, recency=2.0, as_of=today, e=e)
    e.il_credit[:] = 0.0                       # injured players are handled by date instead
    status = dict(zip(s.player_id, s.status))
    # Someone out now only counts from his return date, so the games he is missing aren't held against him again.
    for p, x in status.items():
        if x in T.OUT:
            e.sim.p_active[p] = usual.get(p, 0.75)
    e.sim._cache.clear()
    returns = {int(p): d for p, d in ctx.get("returns", {}).items()}
    st = {int(r["team_id"]): r for r in json.loads(Path(standings).read_text())}
    rosters = {int(t): g.player_id.tolist() for t, g in s.groupby("team_id")}
    days = T.dates(today)
    snaps = [T.strength(e, rosters, d, status, returns) for d in days]
    cats = snaps[0]
    rows = []
    for t in sorted(cats):
        opp_ids = [o for o in cats if o != t]
        pc = e._cat_probs(cats[t], np.stack([cats[o] for o in opp_ids]))     # (opponents, 9 cats)
        pw = e._p_week(pc)                                                   # (opponents,)
        info = st.get(t, {})
        rows.append({
            "team_id": t, "team": info.get("team", e.teams.get(t, str(t))),
            "record": info.get("record", ""), "standing": info.get("rank"),
            "proj_week": round(float(pw.mean()), 4),
            "p_cat": {c: round(float(v), 4) for c, v in zip(CATS, pc.mean(0))},
            "vs": {str(o): round(float(p), 4) for o, p in zip(opp_ids, pw)},
        })
    teams, me = sorted(cats), ctx.get("me")
    if ctx.get("week") and st:
        wlt = {t: [float(x) for x in str(st.get(t, {}).get("record", "0-0-0")).split("-")] for t in teams}
        wins = [wlt[t][0] + (wlt[t][2] if len(wlt[t]) > 2 else 0) / 2 for t in teams]
        o = T.odds(teams, wins, ctx["week"], [T.h2h(e, c, teams) for c in snaps],
                   {int(w): p for w, p in ctx.get("pairs", {}).items()},
                   {me: ctx["my_week_p"]} if ctx.get("my_week_p") is not None else None)
        for r in rows:
            r["odds"] = o[r["team_id"]]
    rows.sort(key=lambda r: -r["proj_week"])
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    pv = T.playoff_values(e, rosters[me], snaps[2], me, status, returns) if me in rosters else {}
    Path(out).write_text(json.dumps({"rows": rows, "playoff_values": {str(p): v for p, v in pv.items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:5])
