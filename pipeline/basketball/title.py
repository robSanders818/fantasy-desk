"""Best lineups, team strength at a date, and playoff / bye / title odds.

Strength is measured at three dates (now, halfway to the playoffs, playoff start). A player listed out
counts from his expected return date; everyone's games-played rate still applies once he is back.
"""
import numpy as np
import pandas as pd

LAST_REGULAR_WEEK = 19
PLAYOFF_START, SEASON_END = "2027-03-15", "2027-04-04"    # weeks 20-22: six teams, seeds 1 and 2 skip week 20
OUT = {"O", "IL", "INJ", "OFS", "SUSP", "NA"}
LINEUP = 17          # active roster spots
HEALTHY = 0.92       # games-played rate of a healthy player (rest days still happen)
SIT_GAIN = 0.0015    # sit a player only if that adds at least this much weekly win probability


def available(ids, date, status, returns, prio):
    """The players expected to be able to play on `date`, best first."""
    ok = []
    for p in ids:
        st = status.get(p, "")
        if st == "OFS":
            continue
        # No return date known: a plain "O" is short-term, anything else is assumed back for the playoffs only.
        back = returns.get(p) or (date if st == "O" else PLAYOFF_START)
        if st in OUT and back > date:
            continue
        ok.append(p)
    return sorted(ok, key=lambda p: -prio.get(p, -9))


def best_lineup(e, ids, opp):
    """Cut to 17 players, then keep sitting anyone whose starts lower the weekly win chance vs `opp` (k, 9 cats)."""
    f = lambda r: float(e._p_week(e._cat_probs(e._cats(e._totals(r)), opp)).mean())
    ids = list(ids)
    cur = f(ids)
    while len(ids) > 1:
        v, d = max((f([p for p in ids if p != q]), q) for q in ids)
        if len(ids) <= LINEUP and v < cur + SIT_GAIN:
            break
        cur, ids = v, [p for p in ids if p != d]
    return ids, cur


def strength(e, rosters, date, status, returns):
    """{team: 9 category values} for every team's best lineup on `date`."""
    act = {t: available(r, date, status, returns, e.sim.prio) for t, r in rosters.items()}
    c = {t: e._cats(e._totals(r)) for t, r in act.items()}
    best = {t: best_lineup(e, act[t], np.stack([c[o] for o in c if o != t]))[0] for t in act}
    return {t: e._cats(e._totals(r)) for t, r in best.items()}


def h2h(e, cats, teams):
    """P(row beats column in a week)."""
    m = np.full((len(teams),) * 2, 0.5)
    for i, a in enumerate(teams):
        for j, b in enumerate(teams):
            if i != j:
                m[i, j] = float(e._p_week(e._cat_probs(cats[a], cats[b][None]))[0])
    return m


def playoff_values(e, mine, cats, me, status, returns):
    """{player: (win% he adds in a playoff week, the same if healthy)}, in points."""
    opp = np.stack([cats[t] for t in cats if t != me])
    f = lambda ids, st: best_lineup(e, available(ids, PLAYOFF_START, st, returns, e.sim.prio), opp)[1]
    without = {p: f([q for q in mine if q != p], status) for p in mine}
    full, out = max(f(mine, status), *without.values()), {}     # sitting anyone is always an option
    for p in mine:
        old = e.sim.p_active.get(p, 0.75)
        e.sim.p_active[p] = max(old, HEALTHY)
        e.sim._cache.clear()
        fit = f(mine, {**status, p: ""})
        e.sim.p_active[p] = old
        e.sim._cache.clear()
        out[p] = (round((full - without[p]) * 100, 1), round(max(fit - without[p], full - without[p]) * 100, 1))
    return out


def odds(teams, wins, week, phases, pairs, this_week=None, n=20000, seed=11):
    """Playoff, bye and title odds. `phases` = h2h matrices (now, later, playoffs); `pairs` = {week: [[a, b]]};
    a week whose matchups aren't known yet is drawn at random. `this_week` = {team: P(win)} overrides."""
    rng, k = np.random.default_rng(seed), len(teams)
    ix = {t: i for i, t in enumerate(teams)}
    now, later, po = phases
    w, rows = np.tile(np.asarray(wins, float), (n, 1)), np.arange(n)
    for wk in range(week, LAST_REGULAR_WEEK + 1):
        m = now if wk < week + 3 else later
        known = pairs.get(wk)
        if known:
            games = [(np.full(n, ix[a]), np.full(n, ix[b])) for a, b in known]
        else:
            perm = rng.permuted(np.tile(np.arange(k), (n, 1)), axis=1)
            games = [(perm[:, i], perm[:, i + 1]) for i in range(0, k, 2)]
        for g, (a, b) in enumerate(games):
            p = m[a, b]
            if wk == week and this_week and known:
                ta, tb = known[g]
                p = this_week[ta] if ta in this_week else 1 - this_week[tb] if tb in this_week else p
            win = rng.random(n) < p
            np.add.at(w, (rows, np.where(win, a, b)), 1)
    seeds = np.argsort(-(w + rng.random((n, k)) * 0.4), axis=1)[:, :6]     # equal records split at random
    play = lambda a, b: np.where(rng.random(n) < po[seeds[rows, a], seeds[rows, b]], a, b)    # a, b = seed numbers
    x, y = play(np.full(n, 2), np.full(n, 5)), play(np.full(n, 3), np.full(n, 4))
    f1 = play(np.zeros(n, int), np.maximum(x, y))          # the top seed meets the lowest one left
    f2 = play(np.ones(n, int), np.minimum(x, y))
    champ = seeds[rows, play(f1, f2)]
    return {t: {"playoffs": round(float((seeds == i).any(1).mean()), 4), "bye": round(float((seeds[:, :2] == i).any(1).mean()), 4),
                "title": round(float((champ == i).mean()), 4)} for t, i in ix.items()}


def dates(today):
    t, p = pd.Timestamp(today), pd.Timestamp(PLAYOFF_START)
    f = lambda d: min(d, p).strftime("%Y-%m-%d") if t < p else t.strftime("%Y-%m-%d")
    return f(t + pd.Timedelta(days=3)), f(t + (p - t) / 2), max(PLAYOFF_START, t.strftime("%Y-%m-%d"))
