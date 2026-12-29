// Shape of the decrypted data bundle (written by the pipeline; see scripts/encrypt.py).

export interface Player {
  id: number;
  name: string;
  team: string;
  pos: string;
  status: string;
}

export type CatMap = Record<string, number>;

export interface Outcome {
  p_win: number;
  exp_cats: number;
  p_cat: CatMap;
  starts: number;
}

export interface PlanStep {
  day: string;
  add: Player;
  drop: Player | null;
  d_win: number;
  d_cats: number;
  p_win_after: number;
}

export interface FreeAgent extends Player {
  avail: string; // "FA" or a waiver-clear date
  games: number;
  day: string;
  drop: Player | null;
  d_win: number;
  d_cats: number;
  d_cat: CatMap;
  d_ros: number; // change in avg weekly win%, rest of season (points)
}

export interface RosterPlayer extends Player {
  slot: string;
  ros_value: number; // avg weekly win% lost if dropped (points)
  week_starts: number;
  droppable: boolean;
  hold_cost?: number; // what dropping him gives up beyond this week, in points of one week's win%
  playoff_value?: number; // win% he adds in a playoff week, with his usual missed games (points)
  playoff_healthy?: number; // the same if he is healthy
  keep_prob?: number; // chance this league would keep him (from Yahoo's preseason rank)
}

export interface RankRow {
  rank: number;
  team_id: number;
  team: string;
  record: string;
  standing: number | null;
  proj_week: number;
  p_cat: CatMap;
  vs: Record<string, number>; // P(win a week) vs each other team, by team_id
  odds?: { playoffs: number; bye: number; title: number };
}

export interface LineupPlayer extends Player {
  cur_slot: string;
  slot?: string;
  d_win?: number;
  game?: string;
  line: Record<string, number>;
}

/** A player in the Live tab. Counting stats are in live.ts's COUNT order. */
export interface LivePlayer {
  id: number;
  name: string;
  team: string;
  status: string;
  slot: string; // Yahoo lineup slot today
  pg: number[]; // expected per game
  fut: number; // expected starts on the days after today
}
export interface LiveInputs {
  date: string;
  before: { me: number[]; opp: number[] }; // week to date, not counting `date`
  me: LivePlayer[];
  opp: LivePlayer[];
}

export interface CategoryLeague {
  league: "basketball";
  generated_at: string;
  team: string;
  opponent: string;
  week: { number?: number; start: string; end: string; sim_from?: string; days?: number };
  adds_used?: number;
  alerts?: { kind: "il" | "activate" | "info"; text: string }[];
  status?: { yahoo: string; scraped_at: string; days_banked: number; stale?: boolean; error?: string; login_expires?: string | null };
  cats: string[];
  punt: string[];
  lower_is_better: string[];
  adds_left: number;
  open_spots: number;
  banked: { me: CatMap | null; opp: CatMap | null };
  projected: { me: CatMap; opp: CatMap };
  current: Outcome;
  with_plan: Outcome;
  ros: { before: number; after: number };
  plan: PlanStep[];
  free_agents: FreeAgent[];
  roster: RosterPlayer[];
  rankings?: RankRow[];
  my_team_id?: number;
  lineup_today?: {
    date: string;
    starters: LineupPlayer[];
    bench: LineupPlayer[];
    locked: LineupPlayer[];
    out: (Player & { game?: string })[];
    no_game: Player[];
    open_slots: string[];
    changes: string[];
  } | null;
  this_week_vs?: WeekVs;
  live?: LiveInputs;
  /** Finished weeks, newest first. */
  history?: (WeekVs & { week: number; start: string; end: string; opp_id: number; opponent: string; record: number[]; result: "W" | "L" | "T" })[];
  season?: {
    weeks: { week: number; start: string; end: string; finished: boolean }[];
    rows: SeasonRow[];
  };
}

export interface WeekVs {
  rows: { team_id: number; team: string; record: number[]; opponent: boolean; cats?: CatMap }[];
  total: number[];
  me?: CatMap;
}

export interface SeasonRow {
  team_id: number;
  team: string;
  cat_record: number[]; // [W, L, T] categories vs actual opponents
  allplay: number[]; // [W, L, T] categories vs every team, every week
  matchups: number[]; // [W, L, T] finished weeks
  vs_all?: number[]; // [W, L, T] matchup results vs every team, every finished week
  totals: CatMap;
}

export interface HkPlayer {
  id: number;
  name: string;
  team: string;
  pos: string;
  status: string;
}

export interface HkPlan {
  steps: {
    day: string; add: HkPlayer; drop: HkPlayer; week_pts: number; games_added: number;
    skater_games: number; goalie_starts: number; total: number;
  }[];
  ros_after: number;
  games: { before: number; after: number; goalies_before: number; goalies_after: number };
  points: { before: number; after: number };
  p_win: number | null;
}

export interface HkWeekVs {
  rows: { team_id: number; team: string; pts: number; opponent: boolean; result: string; by_stat: Record<string, number> | null }[];
  me_by_stat: Record<string, number> | null;
  me_pts: number;
}

export interface HockeyLeague {
  league: "hockey";
  team: string;
  opponent: string;
  my_team_id: number;
  opp_id: number;
  week: { number: number; start: string; end: string; sim_from: string };
  adds_used: number;
  adds_left: number;
  live: { me: number; opp: number; yahoo_proj_me?: number; yahoo_proj_opp?: number };
  projected: { me: number; opp: number };
  p_win: number;
  with_plan: { p_win: number | null; me: number | null };
  ros: { before: number; after: number | null };
  by_stat: { me: Record<string, number>; opp: Record<string, number> };
  player_pts: { me: { name: string; pts: number; bench_pts: number; games: number }[]; opp: { name: string; pts: number; bench_pts: number; games: number }[] };
  lineup_today: {
    starters: (HkPlayer & { slot: string; exp: number; p_play: number })[];
    bench: (HkPlayer & { exp: number; why: string })[];
    no_game: HkPlayer[];
    started: HkPlayer[];
    open_slots: string[];
  };
  plan: { day: string; add: HkPlayer; drop: HkPlayer; week_pts: number; total: number; games_added: number }[];
  plans?: { week: HkPlan | null };
  free_agents: (HkPlayer & { exp_fp: number; day: string; drop: HkPlayer; week_pts: number; total: number; games: number; games_added: number; avail: string })[];
  roster: (HkPlayer & { slot: string; exp_fp: number; p_play: number; keep_value: number; rotatable: boolean; games_left: number; goalie: boolean; week_pts: number })[];
  replacement: Record<string, number>;
  this_week_vs: HkWeekVs;
  /** Finished weeks, newest first. by_stat / player_pts are null until every day of that week is cached. */
  history?: (HkWeekVs & {
    week: number; start: string; end: string; opp_id: number; opponent: string; opp_pts: number; result: string;
    player_pts: HockeyLeague["player_pts"] | null;
  })[];
  rankings: { rank: number; team_id: number; team: string; proj_week: number; win_pct: number }[];
  season: {
    team_id: number; team: string; record: number[]; pf: number; pa: number; allplay: number[]; allplay_pct: number;
    luck: number; playoff_odds: number; first_seed: number; proj_wins: number;
    weeks: { week: number; pts: number; opp_pts: number; opp: number; final: boolean }[];
  }[];
  weekly_sd: number;
  status?: { yahoo: string; scraped_at: string; live_today: number; stale?: boolean; error?: string; login_expires?: string | null };
}

export interface Bundle {
  generated_at: string;
  leagues: { basketball?: CategoryLeague; hockey?: HockeyLeague };
  /** Fine-grained GitHub token (Actions read/write on the repo only), so the page can start an update. */
  refresh?: { repo: string; workflow: string; token: string };
}
