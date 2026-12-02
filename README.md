# pearatings

Python client for the [PEARatings](https://pearatings.com) data API: college baseball (D1, D2, D3, NAIA)
and softball (D1, D2, D3) ratings, projections, player stats, box scores, history and Lookup.
Tables come back as pandas DataFrames.

Full documentation: **https://pearatings.com/api-docs** (every function with its parameters and examples:
[Python endpoints](https://pearatings.com/api-docs/reference/python)).

## Install

```bash
pip install pearatings
```

## Get a key

Pick a tier at **https://api.pearatings.com/billing**. Your key is shown once: copy it.

| Tier | Price | API calls per month | Per minute | Adds |
|---|---|---|---|---|
| Free | $0 | 1,000 | 10 | Current ratings, preseason ratings and PEAR team numbers for every season (rating, PCR, RQI, SOS, AdjO / AdjD, ...); teams and team info (conference, colors, city, X account, logos); games and PEAR's lines for any date, a whole season's games in one call, matchups, team schedules; team season totals (D1 baseball from 2008); projected records and conference strength; team and tournament history |
| Plus | $4.99/month | 10,000 | 60 | Everything in Free, plus ratings on any day of the current season; player leaderboards, rosters, player pages, player search; the projected tournament field; D1 baseball coaches with records and tenures; D1 returning production and transfers; park factors |
| Pro | $9.99/month | 25,000 | 120 | Everything in Plus, plus box scores and play-by-play (single games or a team's whole season, with in-game win probability and postgame win expectancy); starter, reliever, weekend and midweek staff values; team game logs (xR, win expectancy, Excitement); run expectancy tables; Lookup; the season simulation in `projections()`, rest-of-season win simulations, conference tournament odds |
| Max | $19.99/month | 75,000 | 120 | Everything in Pro, plus D1 baseball ratings day by day for every finished season since 2016 (rating, RQI, SOS, RemSOS, PCR) |

Each method's `help()` names its tier when it needs more than Free. Calling one on a lower tier raises `TierError`.

Every request is one call. A team's whole season of box scores or play-by-play is one call; `players()` is one
call for the top 200, and `coaches()` is two. Calls reset on the 1st (UTC). `pear.account()` shows your tier and
calls used this month; `pear.billing_portal()` returns a link to change tier or cancel.

## Set your key

```bash
export PEAR_API_KEY='your-key'        # single quotes if the key has a ! in it
```
or pass it: `Pear(api_key="your-key")`.

## Quick start

```python
from pearatings import Pear

pear = Pear()

ratings = pear.ratings()                               # D1 baseball, current: team, rating, pcr, conference, ...
ratings.attrs["date"]                                  # the day the ratings are from, "2027-04-18"
pear.ratings("2027-04-18")                             # as they stood that day (current season, Plus)
pear.ratings(sport="softball", division="d2")

pear.preseason(2027)                                   # preseason ratings
pear.stats(2025)                                       # PEAR team numbers, end of season 2025
pear.season_totals(2025)                               # team box score totals (ab, h, era, ...), end of 2025

pear.games("2026-04-18")                               # that day's games with PEAR's line and home_win_prob
pear.schedule(2026)                                    # every game of the season in one call
pear.matchup("LSU", "Florida", neutral=True)           # any two teams
pear.team_schedule("LSU", 2026)                        # every game of a team's season
pear.projections()                                     # projected records; on Pro, the season simulation too

pear.players(2026)                                     # top 200 hitters by PRV (limit=None for everyone)
pear.players(2026, side="pitching", sort="p_era", order="asc", conferences=["SEC"], limit=50)
roster = pear.roster("LSU", 2026)
pear.player(roster["player_id"].iloc[0])["games"]      # one player's game-by-game lines

game_id = pear.games("2026-04-18")["game_id"].iloc[0]  # every game has a PEAR game id
box = pear.box_score(game_id)                          # game (a dict), batting, pitching, teams
box["game"]["home"]["team"], box["game"]["home"]["score"]
pear.play_by_play(game_id)                             # one game's plays, with base-out state and win probability
pear.game(game_id)                                     # both
season = pear.team_box_scores("LSU", 2026)             # a team's whole season: games, batting, pitching, teams
pear.team_play_by_play("LSU", 2026)                    # every play of a team's season

pear.history("LSU")                                    # one team's end-of-season numbers, every season
pear.history()                                         # every D1 team's, since 1999
pear.daily_ratings("2024-04-15")                       # D1 rating, RQI, SOS, RemSOS, PCR that day (Max)
pear.team_daily_ratings("LSU", 2024)                   # one team's 2024 day by day (Max)
pear.park_factors(2026)                                # each home park's run effect (Plus)
pear.head_coaches(2026)                                # D1 baseball head coaches with records (Plus)
pear.staffs(2026, team="LSU")                          # one team's staff that season (Plus)
pear.coaches()                                         # every coach since 2014, with head coaching tenures (Plus)
pear.player_search("dawson park")                      # player ids across every season (Plus)
pear.team_game_log("LSU", 2026)                        # per game xR, win expectancy, Excitement (Pro)
pear.team_info()                                       # conference, colors, city, X account, logo
pear.tournament_outlook()                              # projected NCAA field (Plus)

open("lsu.png", "wb").write(pear.logo("LSU"))
```

Every method takes keyword-only `sport` (`"baseball"` default, or `"softball"`) and `division` (`"d1"`
default, `"d2"`, `"d3"`, `"naia"`) unless it exists for one division only, or takes a game id (its sport and division
come from the id). Use `help(pear.games)` for any method's details.

## What comes back

- **One table** → a `DataFrame`; the rest of the response (data date, season, totals) is in `df.attrs`.
- **Anything else** → a `dict`, where every list of records is a `DataFrame`.
- `pear.get("baseball/d1/ratings")` / `pear.post(path, body)` return the raw JSON of any endpoint, with the API's
  own names.

### One name per thing

Every column is lowercase with underscores, and the same thing has the same name in every table.

| Column | Meaning |
|---|---|
| `team`, `conference`, `season`, `division` | the same in every table, so tables join without renaming |
| `rating` | the Team Strength Rating (`rating_rank` its rank, `home_rating` / `away_rating` in a matchup) |
| `pcr`, `pcr_score`, `rqi`, `sos`, `rpi` | resume and schedule numbers |
| `date` | always `"YYYY-MM-DD"`, in columns and in `attrs` |
| `line`, `spread` | PEAR's line as text (`"LSU -1.20"`) and as a number |
| `gqi` | game quality |
| `home_win_prob`, `away_win_prob`, `team_win_prob`, `win_prob` | win probability, always 0 to 1 |
| `home_team`, `away_team`, `home_score`, `away_score` | a game's two sides |
| `conference_game`, `neutral` | True / False |
| `player`, `coach` | a player's or coach's name (`player_id`, `coach_id` their ids) |
| stat columns | baseball's abbreviations in lowercase: `pa`, `hr`, `era`, `k_bb`; pitching starts with `p_`, fielding with `f_` |

## Conveniences

- **Team names.** A name that differs only by case, spaces or punctuation is corrected for you (`"lsu"`,
  `"texas a&m"`). An unknown one raises `NotFoundError` naming the closest teams:
  `No team named "Mississippi State" ... Did you mean "Mississippi St."?` `pear.teams()` lists every name.
- **Rate limits.** When a call passes your tier's per-minute limit, the client waits for the minute to reset
  (60 seconds at most) and sends it again, so a loop over teams just runs. The monthly limit is never waited on.
  `Pear(wait=False)` raises `RateLimitError` instead.

## Methods

| Area | Methods |
|---|---|
| Your account | `account`, `billing_portal` |
| Teams and ratings | `ratings`, `preseason`, `stats`, `season_totals`, `teams`, `team_info`, `conference_ratings`, `combined_ratings`, `park_factors`, `logo`, `conference_logo` |
| Projections | `games`, `schedule`, `matchup`, `team_schedule`, `team_game_log`, `projections`, `simulate_wins` |
| Players | `players`, `roster`, `player`, `player_search`, `returning`, `portal` |
| Box scores and play-by-play | `box_score`, `play_by_play`, `game`, `team_box_scores`, `team_play_by_play`, `team_games`, `run_expectancy` |
| History | `history`, `tournament_history`, `daily_ratings`, `team_daily_ratings` |
| Coaches (D1 baseball) | `coaches`, `head_coaches`, `staffs` |
| Lookup | `lookup_fields`, `lookup` |
| Tournaments | `tournament_outlook`, `conference_tournament_probs` |
| Any endpoint | `get`, `post` |

## Lookup

Find games or player games that meet conditions. Field keys come from `pear.lookup_fields()`.

```python
pear.lookup_fields()                                   # kind, key, label, group, unit

# games where a team scored 25+ in 2026: one row per game, with r_home and r_away
pear.lookup(2026, conditions=[{"kind": "team", "field": "R", "op": ">=", "value": 25, "scope": "either"}])

# 3-homer games, 2021-2026: one row per player game, with the stat line as columns
pear.lookup(2021, 2026, mode="players", role="bat",
            conditions=[{"kind": "player", "field": "HR", "op": ">=", "value": 3}], limit=200)
```
Up to 200 rows per call; `df.attrs["total"]` is the full count, page with `offset=`.

## Errors

All errors subclass `pearatings.PearError` and carry `.status_code`:
`AuthenticationError` (bad or missing key, or a lapsed subscription), `NotFoundError` (unknown team / season),
`InvalidRequestError` (bad parameters), `RateLimitError` (over your tier's limit; `.retry_after` says how many
seconds to wait), `TierError` (the method needs a higher tier; `.required_tier` names it: `"plus"`, `"pro"` or
`"max"`), `APIError` (anything else, e.g. data not available out of season).

## Upgrading to 1.2.0

1.2.0 changes what comes back, so code written for 1.1 needs these edits.

**Columns have one lowercase name per thing.**

| Before | Now |
|---|---|
| `Team`, `Conference`, `Season`, `Date`, `Division` | `team`, `conference`, `season`, `date`, `division` |
| `power_rating`, `Rating`, `tsr` | `rating` |
| `PRR`, `tsr_rank`, `best_tsr_rank` | `rating_rank`, `best_rating_rank` |
| `avg_tsr`, `median_tsr`, `best_team_tsr` | `avg_rating`, `median_rating`, `best_team_rating` |
| `home_pr`, `away_pr` (matchup) | `home_rating`, `away_rating` |
| `PCR`, `PCR_Score`, `RQI`, `SOS`, `GQI`, every other capital | the same in lowercase: `pcr`, `pcr_score`, `rqi`, `sos`, `gqi` |
| `PEAR`, `pear`, `formatted_spread` | `line` |
| `Spread` | `spread` |
| `game_quality` (matchup) | `gqi` |
| `is_conference_game` | `conference_game` |
| `home_wp` (plays) | `home_win_prob` |
| `Location` (games) | `neutral` (True / False) |
| `venue`, `runs`, `opp_runs` (team game log) | `location`, `team_score`, `opp_score` |
| `venue` (park factors) | `team` |
| `year` (tournament history) | `season` |
| `name` (coach tables, player search, `player()`) | `coach`, `player` |
| `W`, `L` (head coaches) | `wins`, `losses` |
| `K/BB`, `2B`, `HR`, `p_ERA`, `xR` | `k_bb`, `2b`, `hr`, `p_era`, `xr` |
| `record.wins`, `projected_record.wins`, ... | `wins`, `projected_wins`, `conf_wins`, `projected_conf_wins`, ... |
| `stats.PA`, `home.team`, `batting.AB` (dotted columns) | `pa`, `home_team`, `batting_ab` |

**Win probabilities are 0 to 1 everywhere.** `matchup()`, `simulate_wins()["distribution"]` and
`conference_tournament_probs()` returned percents.

**Dates are `"YYYY-MM-DD"` everywhere**, in `attrs` too (they were `"June 23, 2026"`).

**Shapes.**
- `team_schedule()` returns the schedule DataFrame (`attrs`: team, date), not a dict.
- `box_score()["game"]` and `game()["game"]` are nested dicts: `game["home"]["team"]`, not `game["home.team"]`.
- `lookup()` puts each condition's value in its own column (`r_home`, `r_away`, `h_total`) in place of a `values`
  list, and names a game's sides `home_team`, `away_team`, `home_score`, `away_score`.
- `players()` returns the top 200 by default (`limit=None` for everyone), and with no season the newest one that
  has player stats.
- `coaches()` has one row per coach with the head coaching record joined on: `head_seasons`, `head_wins`,
  `head_losses`, `best_rating_rank`, `head_team` and a `tenures` list. `staffs()` has a `season` column.
- `billing_portal()` no longer opens a browser unless you pass `open_browser=True`.

**New.** `projections()`, `season_totals()`, `history()` with no team, `Pear(wait=...)`, team name correction.

**Leaving in 2.0.0.** These still work in 1.2.0 and warn when called.

| Leaving | Use instead |
|---|---|
| `team_stats()` | `season_totals()` |
| `conference_projections()`, `season_projection()` | `projections()` |
| `historical_table()` | `history()` with no team |
| `coach_tenures()` | `coaches()`: each coach's row has the head coaching totals and a `tenures` list |
| `team()` | `ratings()` or `stats()`, with `team_schedule()` |
| `team_conferences()`, `conferences()`, `pcr_ranks()` | the `conference` and `pcr` columns of `ratings()` |
| `conference_standings()` | `ratings()`, filtered to one conference |
| `records()` | `stats()` for wins and losses, `projections()` for conference records |
| `twitter()`, `cities()` | `team_info()` |
| `lookup_options()` | `lookup_fields()` |
| `tournament_team()`, `tournament_regionals()` | `tournament_outlook()`, `schedule()` |
| `simulate_bracket()`, `d2_simulate_cary()`, `naia_simulate_regional()`, `naia_simulate_ws()`, `naia_ws_odds()` | no replacement: bracket simulations are leaving the client |

## Help

Join the [PEARatings Discord](https://discord.gg/eSknrFMZZU): ask questions in `#api-help` and report problems in
`#bug-reports`. Never post your API key there. Billing and account questions: pearatings@gmail.com.
