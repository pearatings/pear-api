# pearatings

Python client for the [PEARatings](https://pearatings.com) data API: college baseball (D1, D2, D3, NAIA, JUCO)
and softball (D1, D2, D3) ratings, projections, player stats, box scores, history and Lookup, and the ratings and
schedules with PEAR's projections for football (FBS, FCS), men's and women's basketball and women's volleyball (D1,
D2, D3).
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
| Free | $0 | 1,000 | 10 | Current ratings, preseason ratings and PEAR team numbers for every season (rating, PCR, RQI, SOS, AdjO / AdjD, ...); teams and team info (conference, colors, city, X account, logos); games and PEAR's lines for any date, a whole season's games in one call, matchups, team schedules; team season totals (D1 baseball from 2008); projected records and conference strength; team and tournament history; every division on one rating scale, by season |
| Plus | $4.99/month | 10,000 | 60 | Everything in Free, plus ratings on any day of the current season; player leaderboards, rosters, player pages, player search; the projected tournament field; D1 baseball coaches with records and tenures; returning production, D1 baseball transfers; pregame projections of every game; park factors |
| Pro | $9.99/month | 25,000 | 120 | Everything in Plus, plus box scores and play-by-play (single games, a team's whole season or a division's, with in-game win probability, postgame win expectancy, pitcher roles, starting lineups, and each play's event, count and fielders); team pitching usage, lineups and fielding by position; starter, reliever, weekend and midweek staff values; team game logs (xR, win expectancy, Excitement); run expectancy tables; Lookup; the season simulation in `projections()`, rest-of-season win simulations, conference tournament odds |
| Max | $19.99/month | 75,000 | 120 | Everything in Pro, plus ratings day by day for every finished season: D1 baseball since 1999, every other division since 2021 or 2022 (rating, RQI, SOS, RemSOS, PCR) |

Each method's `help()` names its tier when it needs more than Free. Calling one on a lower tier raises `TierError`.

Every request is one call. A team's whole season of box scores or play-by-play is one call, and so is a
division's whole season of plays; `players()` is one call for the top 200, and `coaches()` is two. Calls reset on the 1st (UTC). `pear.account()` shows your tier and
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
pear.daily_ratings("2024-04-15")                       # rating, RQI, SOS, RemSOS, PCR that day (Max)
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
default, `"d2"`, `"d3"`, `"naia"`, `"juco"`; the last two are baseball only) unless it exists for one division only, or takes a game id (its sport and division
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
- **Retries.** A call that never reached the API (a dropped connection, or a 502 / 503 / 504 from the server in
  front of it while the API restarts) is sent again after 1 second, then 3. An error the API itself returns is
  never retried. `Pear(retries=0)` turns this off.
- **Calls left.** `pear.calls_left` is what your key has left this month as of your last call, and `pear.usage`
  adds the per-minute numbers. Reading them is not a call (`pear.account()` is one).
- **Several seasons at once.** Any `season` argument also takes a list or a range:
  `pear.stats(range(2021, 2027))` makes one call per season and stacks them with a `season` column.
- **Ids.** `pear.find_game("LSU", "2026-04-18")` returns the game id and
  `pear.find_player("Jared Jones", team="LSU")` the player id, one call each.
- **What a column means.** `pear.columns(df)` lists every column of a table you fetched with its meaning,
  `pear.columns("leverage")` searches the dictionary, and `pear.columns()` is all of it. No call.

## Methods

| Area | Methods |
|---|---|
| Your account | `account`, `billing_portal`, `calls_left`, `usage` |
| Teams and ratings | `ratings`, `preseason`, `stats`, `season_totals`, `teams`, `team_info`, `conference_ratings`, `combined_ratings`, `park_factors`, `times_through_order`, `logo`, `conference_logo` |
| Projections | `games`, `schedule`, `pregame`, `preview`, `changes`, `matchup`, `team_schedule`, `team_game_log`, `projections`, `simulate_wins` |
| Players | `players`, `roster`, `player`, `player_search`, `returning`, `portal`, `team_splits`, `player_splits` |
| Box scores and play-by-play | `box_score`, `play_by_play`, `game`, `team_box_scores`, `team_play_by_play`, `team_games`, `season_box_scores`, `season_play_by_play`, `season_game_logs`, `season_pitching_outings`, `season_fielding`, `team_pitching_usage`, `team_lineups`, `team_fielding`, `run_expectancy` |
| History | `history`, `tournament_history`, `daily_ratings`, `team_daily_ratings` |
| Coaches (D1 baseball) | `coaches`, `head_coaches`, `staffs` |
| Lookup | `lookup_fields`, `lookup` |
| Tournaments | `tournament_outlook`, `conference_tournament_probs` |
| Finding things | `find_game`, `find_player`, `columns` |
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

## New in 1.5.0

- **Football, men's and women's basketball and women's volleyball**: `sport="football"` (`division="fbs"` or `"fcs"`),
  `"mens-basketball"`, `"womens-basketball"` and `"womens-volleyball"` (`"d1"`, `"d2"`, `"d3"`). These sports have
  PEAR's ratings (volleyball's with its killshot numbers) and its schedule numbers, all on the Free tier: `ratings`, `preseason`, `teams`, `conference_ratings`,
  `logo`, `conference_logo`, `games`, `schedule`, `changes`, `matchup` and `team_schedule`. Nothing else of them is in
  the API (no box scores, players or team stats).
- **The projection going into every game.** Their `schedule`, `games` and `team_schedule` carry `pregame_win_prob`,
  `pregame_margin` and `pregame_total`: for a finished game, PEAR's numbers from the ratings both teams took into it,
  the ones to grade predictions on. `home_win_prob`, `margin`, `total` and `line` beside them come from the newest
  ratings, which already count the result. Football's going-in numbers start in 2026.
- `ratings(season=...)` gives a past season's final ratings in these sports, and `ratings(week=...)` football's ratings
  as of a week; `games(week=...)` is a football week (0 is the postseason).
- `conference_logo` takes `sport` and `division`, for the sports whose logos are their own.
- `pear.columns()` knows the new columns. The same thing keeps one name: `rating`, `preseason_rating`, `rtsr`, `rwab`,
  `game_control`, `control_plus`, `conf_wins`, `projected_wins`.

```python
pear.ratings(sport="football", division="fbs")
pear.ratings(sport="mens-basketball", season=2025)
games = pear.schedule(sport="womens-basketball", division="d2")
done = games[games["status"] == "final"].dropna(subset=["pregame_win_prob"])
((done["pregame_win_prob"] > 0.5) == (done["home_score"] > done["away_score"])).mean()   # how often the favorite won
pear.matchup("Texas", "Nebraska", sport="womens-volleyball")
```

## New in 1.4.1

- `combined_ratings(season, sport=...)`: every division on one rating scale for any season, baseball since 2022 and
  now softball too, since 2021. A list of seasons stacks them. With no arguments it is current baseball, as before.
- **JUCO baseball**: `division="juco"`, the NJCAA's three divisions, the CCCAA and the NWAC in one pool, 2022 on. It is
  built on final scores: ratings, `stats`, schedules, pregame projections, previews, game logs, matchups, projected
  records and daily ratings. There are no box scores, players, rosters, season totals or Lookup; those raise
  `NotFoundError`.
- **NAIA has everything D2 and D3 have**: box scores, play-by-play, players, rosters, splits, lineups, pitching usage,
  fielding, park factors, run expectancy, Lookup and daily ratings, 2022 on.
- Fixed: `schedule` made a pair of columns for every opponent from another division. That opponent is now in four
  plain columns: `home_other_division`, `home_other_team`, `away_other_division` and `away_other_team`. `games` and the
  `games` table of `team_games` and `team_box_scores` have the same four.
- `schedule`, `games`, `team_schedule`, `season_totals` and the box score tables have the same columns in every season
  and division, empty where a season has nothing for one, so they stack.
- `team_games` has a `decisions` table (each steal, bunt, intentional walk, pinch hitter and pitching change graded) in place of a column of lists.
- Dropped copies: `rank` in `preseason` (the same number as `pcr`), `batting_team`, `batting_opponent`, `pitching_team`
  and `pitching_opponent` in `player`'s games, and the always empty `decision` of a batting `lookup`.
- `season_totals` has doubles, triples, home runs, sacrifices, strikeouts and hits, walks and hit batters allowed in
  every division and season since 2021 or 2022. Most seasons had none of them.
- Fixed: `games(team=...)` and `find_game` found nothing for a team with parentheses in its name, and `find_game`
  could answer with another team's game when one name is part of the other.
- Fixed: `team_lineups` failed for a team with a starter whose position is not known.
- Fixed: `box_score`, `play_by_play`, `game` and `preview` could not find an NAIA game by its id (`B4-...`).

```python
pear.combined_ratings(2025, sport="softball")
pear.combined_ratings(range(2022, 2027))                     # five seasons, with a `season` column
pear.ratings(division="juco")
pear.box_score(pear.find_game("Lewis-Clark (ID)", "2026-04-18", game=1, division="naia"))
```

## New in 1.4.0

- `pregame(season)`: every game's win chance, margin and total from the ratings both teams took into it. `schedule`
  and `team_game_log` carry the chance as `pregame_win_prob`. The `home_win_prob`, `win_prob`, `spread` and `line`
  they already had come from the newest ratings, which count a finished game's result, so don't test predictions on
  those.
- `team_splits` and `player_splits`: totals by dates, site, conference games and opponent rank.
- `preview(game_id)`: projection, ratings, form, team factors and recent starters in one call.
- `season_game_logs`, `season_pitching_outings`, `season_fielding`: a whole division's season, one call each.
- `times_through_order`, and `form`, `bats`, `arms` in `stats` (Pro).
- `changes(since)`: only the games that changed since your last call.
- `games(team=..., season=...)` without a date gives the team's whole season; `schedule` lists TV and stream outlets
  in `media`.
- `returning`, `daily_ratings` and `team_daily_ratings` take `sport` and `division`.

```python
games = pear.pregame(2026).merge(pear.schedule(2026)[["game_id", "home_score", "away_score"]], on="game_id")
pear.team_splits(2026, conference_games=True, opponent_rank=50)
pear.player_splits(2026, side="pitching", start="2026-04-01", team="LSU")
new = pear.changes("2027-03-01"); last = new.attrs["as_of"]     # pass `last` next time
```

## New in 1.3.0

- Box scores: each pitcher's `role` (`starter`, `first_relief`, `middle_relief`, `closer`) in `pitching`, and a
  `lineups` table, each side's starting nine (the starting pitcher is the `pitching` row whose role is `"starter"`).
- Play-by-play: `fielders` on every play, the fielders it names with the player at that position then
  (`plays.explode("fielders")` gives one row per fielder).
- `team_pitching_usage`, `team_lineups` and `team_fielding`: a team's season of pitcher usage (every outing and
  its role), starting lineups, and fielding by position. All Pro tier, like box scores.

```python
usage = pear.team_pitching_usage("LSU", 2026)
usage["pitchers"][["player", "gs", "first_relief", "middle_relief", "closer"]]
pear.team_lineups("LSU", 2026)["lineups"]          # every game's starting nine
pear.team_fielding("LSU", 2026)                    # innings, touches, PO / A / E by position
```

**Every play says what happened.** `event` (1B, K, BB, OUT, SB, ...), the count the last pitch was thrown on
(`balls`, `strikes`), the pitches (`pitch_sequence`, `pitches`) and the kind of contact (`contact`: ground, fly,
line, pop, bunt), so there is no play text to parse:

```python
plays = pear.team_play_by_play("LSU", 2026)
pa = plays[plays["hitter_id"].notna() & plays["event"].notna()]
pa.groupby(["balls", "strikes"])["event"].agg(pa="size", k=lambda e: (e == "K").mean())   # by count
pa[pa["contact"].notna()].groupby("pitcher")["contact"].value_counts(normalize=True)      # ground / fly mix
```
`pear.columns(plays)` explains every column. The count and pitches are blank where the play
text prints none: a count is on about 90% of D1 baseball 2026 plate appearances, 65 to 80% in the other
divisions' 2026 and in D1 baseball back to 2017, about 40% in D2, 10 to 20% in D3 and under 5% in NAIA before 2026.

**A whole season in one call.** `season_box_scores(2026)` returns every batting line, pitching line, team line
and starting lineup of a division's season (one call per table), and `season_play_by_play(2026)` every play
(one call; a D1 season is 850,000 plays, a 32 MB download):

```python
box = pear.season_box_scores(2026)                 # batting, pitching, teams, lineups
box["pitching"].groupby("role")["ip"].count()
plays = pear.season_play_by_play(2026, division="d3")
```
The season files are refreshed when the data updates, so a game finished today arrives with the next update;
`team_box_scores()` and `box_score()` have it at once.

**Removed.** The 21 methods that 1.2.0 marked as leaving (`team_stats()`, `twitter()`, `simulate_bracket()`, ...)
are gone, and so are the REST endpoints that only they called (`pear.get("baseball/d1/twitter")` is a 404 now).
The table at the end of "Upgrading to 1.2.0" lists each with what to use instead.

**Fewer steps.** Retries, `pear.calls_left`, lists of seasons, `find_game()`, `find_player()` and
`pear.columns()`: see Conveniences above. Worked examples are in [`examples/`](https://github.com/pearatings/pear-api/tree/main/examples).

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

**Removed in 1.3.0.** 1.2.0 marked these as leaving and warned when they were called; 1.3.0 removes them. Calling
one raises an `AttributeError` that says what to use instead.

| Removed | Use instead |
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
| `simulate_bracket()`, `d2_simulate_cary()`, `naia_simulate_regional()`, `naia_simulate_ws()`, `naia_ws_odds()` | no replacement: bracket simulations are no longer in the client |

## Help

Join the [PEARatings Discord](https://discord.gg/eSknrFMZZU): ask questions in `#api-help` and report problems in
`#bug-reports`. Never post your API key there. Billing and account questions: pearatings@gmail.com.
