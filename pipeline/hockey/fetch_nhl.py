"""Pull NHL stats and the schedule from the public NHL web API (no auth).

    uv run fetch_nhl.py [--season 20262027]

Writes (replacing only that season's rows; earlier seasons are committed history):
    data/nhl/skaters.csv   one row per player-season (regular season): every stat the league scores
    data/nhl/goalies.csv   one row per goalie-season
    data/nhl/schedule.csv  that season's regular-season games: date, home, away, game_id, state
    data/nhl/goalie_games.csv  goalie game logs so far (who started each game)

Until 2026-12-21 the season totals came from api.nhle.com/stats/rest, which now refuses those queries
("Unsupported request"). Totals now come from each team's club-stats page; hits, blocks, faceoffs and
power-play / shorthanded points (not on that page) are counted from play-by-play. Each finished game is
read once and the running counts are kept in pipeline/cache/nhl_events_<season>.json (public NHL data).
"""
import argparse, json, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "nhl"
CACHE = ROOT.parent / "cache"
WEB = "https://api-web.nhle.com/v1"
TEAMS = ["ANA", "BOS", "BUF", "CAR", "CBJ", "CGY", "CHI", "COL", "DAL", "DET", "EDM", "FLA", "LAK", "MIN",
         "MTL", "NJD", "NSH", "NYI", "NYR", "OTT", "PHI", "PIT", "SEA", "SJS", "STL", "TBL", "TOR", "UTA",
         "VAN", "VGK", "WPG", "WSH"]
EVENTS = ["HIT", "BLK", "FW", "FL", "PPP", "SHP"]


def get(url):
    why = ""
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}"
            if 400 <= e.code < 500 and e.code != 429:   # the request itself is refused; retrying won't help
                break
        except Exception as e:
            why = type(e).__name__
        time.sleep(3 * (i + 1))
    raise RuntimeError(f"{why}: {url}")


def game_events(gid):
    """One game's play-by-play -> ({playerId: [HIT, BLK, FW, FL, PPP, SHP]}, {playerId: team})."""
    d = get(f"{WEB}/gamecenter/{gid}/play-by-play")
    home = d["homeTeam"]["id"]
    abbrev = {d[k]["id"]: d[k]["abbrev"] for k in ("homeTeam", "awayTeam")}
    n = {}

    def add(pid, stat):
        if pid:
            n.setdefault(pid, [0] * len(EVENTS))[EVENTS.index(stat)] += 1

    for p in d["plays"]:
        x, kind = p.get("details", {}), p["typeDescKey"]
        if kind == "hit":
            add(x.get("hittingPlayerId"), "HIT")
        elif kind == "blocked-shot" and x.get("reason") != "teammate-blocked":
            add(x.get("blockingPlayerId"), "BLK")
        elif kind == "faceoff":
            add(x.get("winningPlayerId"), "FW")
            add(x.get("losingPlayerId"), "FL")
        elif kind == "goal" and p["periodDescriptor"]["periodType"] != "SO":
            # situationCode: away goalie, away skaters, home skaters, home goalie. An extra attacker for a
            # pulled goalie isn't a power play, so take him off the count.
            ag, a, h, hg = (int(c) for c in p["situationCode"])
            a, h = a - (ag == 0), h - (hg == 0)
            edge = h - a if x["eventOwnerTeamId"] == home else a - h
            if edge:
                for k in ("scoringPlayerId", "assist1PlayerId", "assist2PlayerId"):
                    add(x.get(k), "PPP" if edge > 0 else "SHP")
    return n, {r["playerId"]: abbrev[r["teamId"]] for r in d.get("rosterSpots", [])}


def events(season, sched, workers=4):
    """Season-to-date event counts per player, reading only games not already in the cache."""
    path = CACHE / f"nhl_events_{season}.json"
    c = json.loads(path.read_text()) if path.exists() else {"games": [], "counts": {}, "last": {}}
    have = set(c["games"])
    todo = [(g.game_id, g.date) for g in sched[sched.state.isin(["OFF", "FINAL"])].itertuples() if g.game_id not in have]
    CACHE.mkdir(exist_ok=True)
    for i in range(0, len(todo), 40):               # saved as it goes, so a failure keeps what was read
        part = todo[i:i + 40]
        with ThreadPoolExecutor(workers) as ex:
            got = list(ex.map(lambda g: game_events(g[0]), part))
        for (gid, day), (n, teams) in zip(part, got):
            for pid, v in n.items():
                old = c["counts"].get(str(pid), [0] * len(EVENTS))
                c["counts"][str(pid)] = [x + y for x, y in zip(old, v)]
            for pid, team in teams.items():
                if day >= c["last"].get(str(pid), ["", ""])[0]:
                    c["last"][str(pid)] = [day, team]
            c["games"].append(int(gid))
        c["games"].sort()
        path.write_text(json.dumps(c, separators=(",", ":"), sort_keys=True))
    return c


def club_rows(season, teams=TEAMS):
    """Every (team, player) season line from the club-stats pages."""
    sk, go = [], []
    for t in teams:
        d = get(f"{WEB}/club-stats/{t}/{season}/2")
        for key, rows in (("skaters", sk), ("goalies", go)):
            for r in d[key]:
                rows.append({**r, "team": t, "name": f"{r['firstName']['default']} {r['lastName']['default']}"})
        time.sleep(0.2)
    return pd.DataFrame(sk), pd.DataFrame(go)


def _combine(df, sums, ev, season):
    """One row per player: a traded player's teams are added up, his current team listed last."""
    rows = []
    for pid, g in df.groupby("playerId"):
        now = ev["last"].get(str(pid), ["", ""])[1]
        teams = sorted(g.team, key=lambda t: t == now)
        rows.append({"season": season, "playerId": pid, "name": g.name.iloc[0], "teams": ",".join(teams),
                     "pos": g.positionCode.iloc[0] if "positionCode" in g else "G",
                     **{k: g[c].sum() for k, c in sums.items()}})
    return pd.DataFrame(rows)


def skaters(season, club, ev):
    club = club.assign(toi=club.avgTimeOnIcePerGame * club.gamesPlayed)
    df = _combine(club, {"GP": "gamesPlayed", "toi": "toi", "G": "goals", "A": "assists", "PM": "plusMinus",
                         "PIM": "penaltyMinutes", "SHG": "shorthandedGoals", "SOG": "shots"}, ev, season)
    n = pd.DataFrame([ev["counts"].get(str(p), [0] * len(EVENTS)) for p in df.playerId], columns=EVENTS, index=df.index)
    df = pd.concat([df, n], axis=1)
    df["TOI"] = (df.toi / df.GP).round(4)
    df["SHA"] = (df.SHP - df.SHG).clip(lower=0)
    return df[["season", "playerId", "name", "pos", "teams", "GP", "TOI", "G", "A", "PM", "PIM", "PPP",
               "SHG", "SHA", "SOG", "FW", "FL", "HIT", "BLK"]]


def goalies(season, club, ev):
    df = _combine(club, {"GP": "gamesPlayed", "GS": "gamesStarted", "W": "wins", "GA": "goalsAgainst", "SV": "saves",
                         "SA": "shotsAgainst", "SHO": "shutouts"}, ev, season)
    return df[["season", "playerId", "name", "teams", "GP", "GS", "W", "GA", "SV", "SA", "SHO"]]


def schedule(season):
    seen, rows = set(), []
    for t in TEAMS:
        for g in get(f"{WEB}/club-schedule-season/{t}/{season}")["games"]:
            if g["gameType"] != 2 or g["id"] in seen:
                continue
            seen.add(g["id"])
            rows.append({"game_id": g["id"], "date": g["gameDate"], "home": g["homeTeam"]["abbrev"],
                         "away": g["awayTeam"]["abbrev"], "state": g["gameState"]})
        time.sleep(0.3)
    return pd.DataFrame(rows).sort_values(["date", "game_id"])


def goalie_games(season, ids):
    rows = []
    for pid in ids:
        d = get(f"{WEB}/player/{pid}/game-log/{season}/2")
        for g in d.get("gameLog", []):
            rows.append({"playerId": pid, "date": g["gameDate"], "team": g["teamAbbrev"],
                         "GS": g.get("gamesStarted", 0), "decision": g.get("decision", ""),
                         "SA": g.get("shotsAgainst", 0), "GA": g.get("goalsAgainst", 0),
                         "SHO": g.get("shutouts", 0)})
        time.sleep(0.2)
    return pd.DataFrame(rows)


def refresh(season):
    """Rewrite one season's rows in the CSVs; returns (skaters, goalies, games, goalie game logs) counts."""
    OUT.mkdir(parents=True, exist_ok=True)
    sched = schedule(season)
    ev = events(season, sched)
    club_sk, club_go = club_rows(season)
    sk, go = skaters(season, club_sk, ev), goalies(season, club_go, ev)
    for name, new in (("skaters", sk), ("goalies", go)):
        path = OUT / f"{name}.csv"
        old = pd.read_csv(path)
        old = old[old.season != season]
        known = old.drop_duplicates("playerId", keep="last").set_index("playerId").name
        new["name"] = new.playerId.map(known).fillna(new.name)   # one spelling per player ("Matt"/"Matthew"): Yahoo is matched by name
        pd.concat([old, new]).to_csv(path, index=False)
    sched.to_csv(OUT / "schedule.csv", index=False)
    gg = goalie_games(season, go.playerId.unique())
    gg.to_csv(OUT / "goalie_games.csv", index=False)
    return len(sk), len(go), len(sched), len(gg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=20262027)
    n = refresh(ap.parse_args().season)
    print(f"skaters {n[0]}, goalies {n[1]}, games {n[2]}, goalie game logs {n[3]}")


if __name__ == "__main__":
    main()
