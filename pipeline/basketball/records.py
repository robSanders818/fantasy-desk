"""Category records from daily active-lineup totals: this week vs every team, and the season so far.

Totals are [FGM, FGA, FTM, FTA, 3PTM, PTS, REB, AST, ST, BLK, TO]. FG% and FT% are made / attempted
over the period; TO is lower-is-better; equal values are ties.
"""
from datetime import date, timedelta

CATS = ["FG%", "FT%", "3PTM", "PTS", "REB", "AST", "ST", "BLK", "TO"]
SEASON_START = date(2026, 10, 20)
WEEK2_START = date(2026, 10, 26)       # week 1 is the short opening week (Tue-Sun)


def schedule(ends: dict, upto: int) -> dict[int, tuple[date, date]]:
    """{week: (first day, last day)} for weeks 1..upto. `ends` maps week -> last day (ISO) as Yahoo
    states it; a week missing there falls back to Mon-Sun (week 1: opening day to the first Sunday)."""
    out, start = {}, SEASON_START
    for w in range(1, upto + 1):
        e = ends.get(str(w))
        end = date.fromisoformat(e) if e else (WEEK2_START - timedelta(days=1) if w == 1 else start + timedelta(days=6))
        out[w] = (start, end)
        start = end + timedelta(days=1)
    return out


def add(a: list[float], b: list[float]) -> list[float]:
    return [x + y for x, y in zip(a, b)]


def cats(t: list[float]) -> dict:
    return {"FG%": t[0] / t[1] if t[1] else 0.0, "FT%": t[2] / t[3] if t[3] else 0.0,
            "3PTM": t[4], "PTS": t[5], "REB": t[6], "AST": t[7], "ST": t[8], "BLK": t[9], "TO": t[10]}


def compare(a: list[float], b: list[float]) -> list[int]:
    """[wins, losses, ties] for team a vs team b over the same period."""
    ca, cb = cats(a), cats(b)
    w = l = t = 0
    for c in CATS:
        x, y = (-ca[c], -cb[c]) if c == "TO" else (ca[c], cb[c])
        if abs(x - y) < 1e-9:
            t += 1
        elif x > y:
            w += 1
        else:
            l += 1
    return [w, l, t]


def period_totals(days: dict, start: date, end: date, teams: list[int]) -> dict[int, list[float]]:
    out = {t: [0.0] * 11 for t in teams}
    d = start
    while d <= end:
        for t, v in days.get(d.isoformat(), {}).items():
            if int(t) in out:
                out[int(t)] = add(out[int(t)], v)
        d += timedelta(days=1)
    return out


def shown(t: list[float]) -> dict:
    """Category values for display: percentages to 4 places, counts as integers."""
    return {k: round(v, 4) if "%" in k else int(round(v)) for k, v in cats(t).items()}


def this_week(week_tot: dict[int, list[float]], me: int, opp: int, names: dict[int, str]) -> dict:
    """My week-to-date categories vs every team's: W-L-T and the values behind it."""
    rows, total = [], [0, 0, 0]
    for t in sorted(week_tot):
        if t == me:
            continue
        r = compare(week_tot[me], week_tot[t])
        total = [x + y for x, y in zip(total, r)]
        rows.append({"team_id": t, "team": names.get(t, str(t)), "record": r, "opponent": t == opp,
                     "cats": shown(week_tot[t])})
    rows.sort(key=lambda x: (-x["opponent"], -(x["record"][0] - x["record"][1])))
    return {"rows": rows, "total": total, "me": shown(week_tot[me])}


def week_range(w: int, today: date, weeks: dict) -> tuple[date, date]:
    start, end = weeks[w]
    return start, min(end, today)


def result(r: list[int]) -> int:
    """Index into [W, L, T] for a category record (one-win H2H: most categories wins the week)."""
    return 0 if r[0] > r[1] else 1 if r[1] > r[0] else 2


def history(days: dict, pairs: dict, today: date, names: dict[int, str], me: int, weeks: dict) -> list[dict]:
    """Each finished week, newest first: final categories for you, your opponent and every team
    (same shape as this_week, so the page reuses its views)."""
    teams = sorted(names)
    out = []
    for w in sorted(weeks):
        if weeks[w][1] >= today:
            continue
        start, end = week_range(w, today, weeks)
        opp = next((b if a == me else a for a, b in pairs.get(str(w), []) if me in (a, b)), None)
        if opp is None:
            continue
        tot = period_totals(days, start, end, teams)
        v = this_week(tot, me, opp, names)
        mine = next(r["record"] for r in v["rows"] if r["opponent"])
        out.append({"week": w, "start": start.isoformat(), "end": end.isoformat(), "opp_id": opp,
                    "opponent": names.get(opp, str(opp)), "record": mine, "result": "WLT"[result(mine)], **v})
    return out[::-1]


def season(days: dict, pairs: dict, today: date, names: dict[int, str], weeks: dict) -> dict:
    """Season so far (through today, live): category record vs actual opponents, all-play
    record, matchup W-L-T, and category totals."""
    teams = sorted(names)
    acc = {t: {"cat": [0, 0, 0], "allplay": [0, 0, 0], "matchups": [0, 0, 0], "vs_all": [0, 0, 0], "tot": [0.0] * 11}
           for t in teams}
    out_weeks = []
    for w in sorted(weeks):
        if weeks[w][0] > today:
            continue
        start, end = week_range(w, today, weeks)
        tot = period_totals(days, start, end, teams)
        finished = end < today
        for t in teams:
            acc[t]["tot"] = add(acc[t]["tot"], tot[t])
            for o in teams:
                if o != t:
                    r = compare(tot[t], tot[o])
                    acc[t]["allplay"] = [x + y for x, y in zip(acc[t]["allplay"], r)]
                    if finished:   # vs all: the matchup result against every team, finished weeks
                        acc[t]["vs_all"][result(r)] += 1
        for a, b in pairs.get(str(w), []):
            if a not in tot or b not in tot:
                continue
            ra = compare(tot[a], tot[b])
            acc[a]["cat"] = [x + y for x, y in zip(acc[a]["cat"], ra)]
            acc[b]["cat"] = [x + y for x, y in zip(acc[b]["cat"], [ra[1], ra[0], ra[2]])]
            if finished:   # a matchup only counts in W-L-T once its week is over
                res = result(ra)
                acc[a]["matchups"][res] += 1
                acc[b]["matchups"][[1, 0, 2][res]] += 1
        out_weeks.append({"week": w, "start": start.isoformat(), "end": end.isoformat(), "finished": finished})
    rows = []
    for t in teams:
        c = cats(acc[t]["tot"])
        rows.append({"team_id": t, "team": names[t], "cat_record": acc[t]["cat"], "allplay": acc[t]["allplay"],
                     "matchups": acc[t]["matchups"], "vs_all": acc[t]["vs_all"],
                     "totals": {k: round(v, 4) if "%" in k else round(v) for k, v in c.items()}})
    rows.sort(key=lambda r: -(r["allplay"][0] + r["allplay"][2] / 2) / max(sum(r["allplay"]), 1))
    return {"weeks": out_weeks, "rows": rows}
