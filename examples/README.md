# Examples

Short scripts that each answer one question. Set `PEAR_API_KEY`, then `python examples/<name>.py`.

| Script | What it does | Tier | API calls |
|---|---|---|---|
| `ratings_and_matchup.py` | Top 10 by rating, one matchup, a day's games with PEAR's lines | Free | 3 |
| `team_season.py` | One team's season: schedule, results against the line, record by month | Free | 1 |
| `seasons_at_once.py` | Six seasons of team numbers in one table; the biggest year-over-year jumps | Free | 6 |
| `player_lookup.py` | Find a player by name and team; career by season; this season's leaders | Plus | 3 |
| `box_score.py` | Find a game by team and date; lineups, pitcher roles, the biggest play | Pro | 2 |
| `pitch_counts.py` | A team's hitters by count, and its pitchers' ground / fly mix | Pro | 1 |
| `fielding.py` | Fielding by position, and who fielded every ball in play | Pro | 2 |
| `bullpen_usage.py` | Who starts, who closes, and who pitched on no rest | Pro | 1 |
| `whole_season.py` | A division's whole season of pitching lines and plays; league rates by count | Pro | 2 |

Every script ends by printing `pear.calls_left`, the calls your key has left this month.
`pear.columns(df)` explains the columns of any table these scripts print.
