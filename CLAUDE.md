# Fantasy Desk

Daily fantasy recommendations for all of the user's leagues, published as an encrypted phone web app.
Public repo robSanders818/fantasy-desk. Live at https://robsanders818.github.io/fantasy-desk/.

**This repo is the main home for the in-season models.** Edit models here, not in the old project folders:
- `pipeline/basketball/`: Yahoo 9-cat keeper league 13126. The old `~/Documents/Coding/Basketball` keeps draft-era work (draft app, keeper model, history) and is no longer where in-season models change.
- `pipeline/hockey/`: Yahoo H2H points league 41313. `~/Documents/Coding/Hockey` keeps the original research (backtest, notes in its CLAUDE.md).
- Soccer and football (Sleeper) come later, in `pipeline/soccer/` and `pipeline/football/`.

## Layout
```
web/                       React + Vite + Tailwind PWA; one tab per sport (Matchup, Moves, Roster, Rankings)
pipeline/
  crypt.py, cache.py, inputs.py    shared: encryption, per-sport caches, packing model inputs
  run_basketball.py, run_hockey.py one runner per sport -> pipeline/out/<sport>.json
  basketball/                      models (model.py, draft_engine.py, lineups.py, season.py, stream.py,
                                   records.py, rankings.py) + yahoo.py scraper; inputs.fdk = encrypted inputs
  hockey/                          models (model.py, league.py, scoring.py) + yahoo_hk.py + fetch_nhl.py;
                                   data/nhl/{skaters,goalies}.csv history committed (public NHL data)
                                   (season totals from api-web club-stats; hits/blocks/faceoffs/PPP/SHA counted from play-by-play,
                                   running counts in pipeline/cache/nhl_events_<season>.json; api.nhle.com/stats/rest refuses queries since 2026-12-21)
  cache/<sport>.fdk                encrypted caches (daily team totals, weekly scores/pairs)
scripts/encrypt.py         bundles every sport's JSON into web/public/data/desk.fdk
.github/workflows/update.yml   ~9:00 and ~17:30 ET + on demand; one step per sport; then deploy.yml
```

## Rules
- **The repo is public.** Never commit league data unencrypted: rosters, team names and recommendations all go through `crypt.py`. Actions logs are public, so runners log only counts and timings. Runners send model subprocess output to /dev/null because tracebacks can name players.
- **Passphrase:** `$FD_PASSPHRASE` in CI, or the macOS Keychain item `fantasy-desk` locally. Never print it.
- **Secrets:** YAHOO_COOKIES (from `uv run --group local yahoo_session.py`, which reads Brave), FD_PASSPHRASE, and FD_REFRESH_TOKEN (fine-grained, Actions read/write on this repo only; it is put in the encrypted bundle for the page's Refresh button).
- **Player matching (basketball):** pass Yahoo player ids between scripts, never names. Yahoo shortens long names on some pages ("S. Gilgeous-Alexander").
- **Drops (basketball planner):** a move must beat the dropped player's `hold_cost`: rest-of-season edge over the best free agent x weeks left, plus keeper/trade value (`KEEPER_VALUE`, a judgement call, x keeper probability from preseason rank). No never-drop list: the user wants value weighed, not players blocked.
  Playoff weeks count `PLAYOFF_WEIGHT` (5) times a regular week in that cost.
- **Bot commits land on main** (data and caches), so `git pull --rebase` before pushing. A local runner run also rewrites `pipeline/cache/*.fdk`. Either commit that or `git checkout` it before pulling.
- **Yahoo pacing:** about 2.5 s between requests; Yahoo returns 999 after about 180 fast ones.
  - Basketball runs use about 45 requests and hockey about 45.
  - Backfills run locally (`--backfill 99` for basketball; hockey's first run fetches every week's scoreboard once).
- **Run locally:** `uv run --group local pipeline/run_<sport>.py --local`, then `cp pipeline/out/<sport>.json web/sample/` and `cd web && npx vite`. In dev, the page loads the unencrypted samples.
- **The user decides publishing actions:** creating repos and enabling Pages were blocked for Claude, and the user ran them.

## Failures
- **Yahoo login (fixed 2026-11-04):** the old "expires every ~5 days" was a bug. Cookies were saved as a flat name->value dict, so same-named per-site cookies (SPTB on each fantasy sub-site) clobbered each other, and the Fantasy site looped back to login.
  - `yahoo_session.py` now saves only the main login cookies (`.yahoo.com` / `login.yahoo.com`, T/Y valid ~6 months) with domain, path and expiry. The scrapers build a domain-scoped jar (`cookie_jar()`), and the Fantasy session (SPT/SPTB) is re-issued on each run via the login.yahoo.com redirect.
  - The page warns 14 days before `status.login_expires`.
  - A dead login (redirect loop) raises SessionExpired.
- A failed runner writes `pipeline/out/<sport>.error.json` (reason only). `encrypt.py --keep-previous` then republishes that sport's last data with `status.stale` + `status.error`, and the page shows a red banner. The page also shows the banner when the week shown has already ended.
- The `check` job in update.yml fails the run (red X + email) if any sport failed.
- **Yahoo redirect change (fixed 2026-11-20):** since ~11-08 the first request of a run sets SPT/SPTB mid-redirect but ends on login.yahoo.com/manage_account, so every run reported "session expired" although the login was fine. `get()` now asks again once when it lands on login.yahoo.com. Before re-running yahoo_session.py, check whether the login really is dead: the login page returns manage_account (signed in) vs a username form (signed out).
- Fix an expired login: `uv run --group local yahoo_session.py` (the user runs it), then tap Refresh.

## Sport notes
- **Basketball:** Yahoo's matchup page loads its scores with JavaScript, so week-to-date totals are summed from each day's active lineup (`/{team}?date=D&stat1=S&stat2=D`).
  - IL slot or INJ status = out all week; "O" in an active slot = out today only.
  - Players whose game today has started are counted from their live stats, not simulated again.
  - Roster tab "Today's lineup" (stream.py `today_lineup`): each player with a game is valued by P(win week) with him starting minus benched today. Slots fill in that order, most specific slot first. The tab lists the changes vs the current Yahoo slots. Game and tip-off text comes from Yahoo's day page.
- **Hockey:** the scoreboard `/?matchup_week=W` gives every team's live points and Yahoo's projection. Daily lineup pages give player points and the stat breakdown.
  - The Moves plan (user's choice, 2026-10-28) maximizes **this week's points** by cycling only the **rotatable** spots: players at or below waiver level, where keep value V ≤ 0.5. So more games means more points, at no season cost.
  - Each move reports the lineup games added (skater games / goalie starts, from the lineup simulation, not NHL schedule counts) and the points added.
  - The full-value planner (this week + rest-of-season change × weeks left, any drop) still ranks the free-agent board. It respects positions (no Util slot), and there are no protected players.
  - Players whose NHL game today has already started (schedule state) can't count today.
  - Weekly SD comes from finished weeks' scores. Playoff odds: 20,000 simulations, top 4, ties broken by PF.

## Week history and vs all (2026-11-20)
- Matchup tab has a week picker: `history` in each sport's JSON holds every finished week, newest first. Basketball rebuilds it from the day cache (`records.history`). Hockey uses the scoreboard's final scores, plus stat and player detail from the cached daily lineups.
- Hockey backfills earlier weeks' daily lineups 4 days per run (`--backfill`, 10 requests a day). A finished week whose saved days don't add up to the final score for every team is dropped and fetched again when it misses by more than 5 points or 2% (stat corrections move totals a few points; a day saved mid-games is off by tens). Its detail shows only once it matches.
- Basketball tracks `final` days in its cache. A day saved before it ended is fetched again.
- Rankings > Season: "vs All" = matchup record against every team every finished week (basketball: by categories won; hockey: by points). Basketball's old category all-play is now "Cat all-play".
- **Week dates come from Yahoo (2026-12-07).** Yahoo can merge weeks into an extended matchup (basketball week 7 = Nov 30 - Dec 13). `yahoo.week_end` reads "Week N stats may change when stat corrections are applied on Monday, Dec 14" from each week's matchup page (cached in the basketball cache `week_ends`), and `records.schedule` builds {week: (start, end)}. Adds used / allowed come from the team page ("You have used 1 of your 3 player adds"). Hockey still assumes Mon-Sun weeks.

## Playoff focus (basketball, 2026-12-29)
- The user is all but certain to make the playoffs, so value is judged by title odds: missed games now matter little, health in weeks 20-22 matters a lot.
  Moving the whole playoffs by 5 points is worth about 4-5x moving the whole rest of the regular season by 5.
- `title.py`: team strength at three dates (now, halfway, playoff start). Players listed out count from ESPN's return date
  (`context.json`, matched by name to Yahoo ids; falls back to Yahoo statuses) at their usual games-played rate, not one lowered by this absence.
- Lineups there sit any player whose starts lower the weekly win chance. Filling slots by overall rank alone started poor-percentage players and overstated trades.
- Playoff, bye and title odds: 20,000 simulations; six teams, top two skip week 20 (the bye is assumed from last season's bracket). Future matchups are cached in `future_pairs`.
- Roster tab "Playoff week": win% a player adds in a playoff week, as expected and if healthy.

## Live tab (basketball)
- `web/src/live.ts` scores today in the browser: ESPN scoreboard + box scores (CORS `*`) every 20 s while the tab is visible, added to
  `d.live.before` (Yahoo totals before today), then a 4,000-run simulation of the time left. Seeded, so odds only move when stats do.
- Inputs come from the pipeline as `d.live` (today's lineup slots, per-game rates, expected starts after today). Yahoo lineup changes
  and adds only show after an update run.
- Players match ESPN by team + normalized name (accents, punctuation and Jr/III dropped).
- The Python model counts a game already under way only up to the scrape, so the Matchup tab's odds lag during games; use Live.
- A claude.ai artifact can't do this: artifact pages can't call other hosts.
