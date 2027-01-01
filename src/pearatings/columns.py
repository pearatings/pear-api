"""What each column of the client's tables means: `Pear.columns()` reads this file. No API call.

COLUMNS has one entry per name. Names built by a rule (`x_rank`, `d_x`, `home_x`, `batting_x`, `pos_ss`, `slot_3`,
...) are worked out from the entry of the name they are built on (describe / meaning).
"""
import re
from typing import Iterable, Optional, Union

import pandas as pd

COLUMNS = {
    # who and when
    "team": "Team name, spelled as pear.teams() lists it.",
    "conference": "The team's conference.",
    "season": "Season, the year it is played in.",
    "division": 'Division: D1, D2, D3, NAIA or JUCO. Football: FBS or FCS.',
    "date": "Date, YYYY-MM-DD.",
    "time": 'Start time as the school lists it, when it does. Football and basketball: the start in UTC.',
    "game_id": "PEAR game id (\"B1-2026-08361\": sport letter, division number, season, number). Pass it to "
               "box_score(), play_by_play() or game(). JUCO games have no box score. Football ids are numbers "
               "(\"401856766\"), basketball's start with M or W (\"M2700001\") and volleyball's with V; those sports have"
               " no box score in the API.",
    "player_id": "PEAR player id (\"P00012345\"), the same in every season and on every team. Pass it to player().",
    "player": "The player's name.",
    "first_name": "First name.",
    "last_name": "Last name.",
    "coach_id": "PEAR coach id, the same in every season.",
    "coach": "The coach's name.",
    "opponent": "The opponent.",
    "location": "Where the team played: home, away or neutral.",
    "neutral": "True for a neutral site.",
    "site": "Where the team played: \"\" at home, \"@\" away, \"N\" neutral.",
    "side": "Which team the row belongs to: home or away.",
    "home_team": "The home team (at a neutral site, the team listed as home).",
    "away_team": "The away team.",
    "home": "True when the player's team was the home team (player tables); the home team's line (a box score's "
            "`game`).",
    "away": "The away team's line (a box score's `game`).",
    "conference_game": "True when the two teams are in the same conference and the game counts in its standings.",
    "color": "The team's main color, hex.",
    "alt_color": "The team's second color, hex.",
    "city": "The school's city.",
    "state": "The school's state.",
    "twitter": "The team's X account.",
    "logo": "The path of the team's logo; pear.logo(team) returns the image.",

    # ratings and resume
    "rating": "Team Strength Rating (TSR), in runs. The division's average team is 0, and the gap between two teams' "
              "ratings is the expected margin on a neutral field. Football: points. Basketball: points per 100 "
              "possessions. Volleyball: points per set.",
    "rating_rank": "Rank by rating in the division (1 is best).",
    "calibrated_rating": "The rating on D1's scale, so teams of different divisions can be compared.",
    "pcr": "PEAR's Composite Ranking: the rank of the team's resume (1 is best), from who it played and who it "
           "beat. The number for tournament bids and host sites.",
    "pcr_score": "The score PCR ranks: 40% Win/Loss and 60% Resume Quality (higher is better).",
    "rqi": "Rank by Resume Quality (1 is best). In history() without a team it is the Resume Quality value.",
    "resume_quality": "Resume Quality: the team's wins and losses against what a bubble team would be expected to "
                      "do against the same schedule. A win adds, a loss subtracts, by more the better the opponent "
                      "and the harder the site.",
    "colley": "The Win/Loss rating: every win and loss, weighed by the opponents' records and their opponents' "
              "behind them. Margins and the rating play no part.",
    "record": "Wins-losses.",
    "wins": "Wins.",
    "losses": "Losses.",
    "conf_wins": "Conference wins.",
    "conf_losses": "Conference losses.",
    "sos": "Strength of schedule rank (1 is the hardest). In history() without a team it is the value "
           "`avg_expected_wins`. Football, basketball and volleyball: the value itself, with `sos_rank` its rank. "
           "Football: the wins the #12 team would be expected to have against the schedule, over 12 games (lower is "
           "harder). Basketball and volleyball: the average rating of the opponents (higher is harder).",
    "avg_expected_wins": "The share of its games an average team would be expected to win against this schedule: "
                         "lower is harder. `sos` ranks it.",
    "ncsos": "Non-conference strength of schedule rank (1 is the hardest).",
    "nc_expected_wins": "The share of the non-conference games an average team would be expected to win; `ncsos` "
                        "ranks it.",
    "remsos": "Strength of the remaining schedule, as a rank (1 is the hardest).",
    "rem_avg_expected_wins": "The share of the remaining games an average team would be expected to win; `remsos` "
                             "ranks it.",
    "sor": "Strength of record rank: wins above what an average team would be expected to have against the same "
           "schedule (1 is best).",
    "wins_above_bubble": "Wins above what a bubble team would be expected to have against the same schedule (WAB).",
    "wab": "Wins above bubble: wins above what a bubble team would be expected to have against the same schedule.",
    "q1": "Record in Quadrant 1 games (the toughest: by the opponent's PCR rank and the site). Basketball: by the "
          "opponent's rating rank and the site.",
    "q2": "Record in Quadrant 2 games.",
    "q3": "Record in Quadrant 3 games.",
    "q4": "Record in Quadrant 4 games (the easiest).",
    "rpi": "RPI rank (the NCAA's formula; PEAR uses it in no rating).",
    "wpoe_pct": "Winning percentage above what the team's rating expected against its schedule.",
    "adjo": "Adjusted offense: the runs per game (9 innings; 7 in softball) the offense scores against an average "
            "team of the division at a neutral park, adjusted for the opponents faced. Higher is better. Basketball: "
            "the points per 100 possessions the offense scores against an average team. Volleyball: the offense's "
            "part of the rating, in points per set.",
    "adjd": "Adjusted defense: the runs per game the pitching and defense allow against an average team of the "
            "division at a neutral park, adjusted for the opponents faced. Lower is better. Basketball: the points "
            "per 100 possessions the defense allows an average team (lower is better). Volleyball: the defense's part"
            " of the rating, in points per set (higher is better).",
    "oppadjo": "The average AdjO of the opponents the team has played.",
    "oppadjd": "The average AdjD of the opponents the team has played.",
    "rank": "The row's place in its table's order (players(): by the sort you asked for; conference_ratings(): by "
            "strength; preseason(): by rating).",

    # football, basketball and volleyball
    "offensive_rating": "Football: the points the offense is expected to score against an average team.",
    "defensive_rating": "Football: the points the defense is expected to allow an average team (lower is better).",
    "preseason_rating": "The rating the season started from.",
    "preseason_adjo": "The AdjO the season started from.",
    "preseason_adjd": "The AdjD the season started from.",
    "preseason_offense": "The offense's part of the preseason rating (football: points; basketball: points per 100 "
                         "possessions above the division's average). Higher is better.",
    "preseason_defense": "The defense's part of the preseason rating, on the same scale as preseason_offense. Higher "
                         "is better.",
    "rtsr": "Raw Team Strength Rating (rTSR): the rating from this season's games alone, with no preseason in it.",
    "rwab": "Raw Wins Above Bubble (rWAB): wins minus the wins a bubble team would expect from the same games, with "
            "each game's chance from the two teams' rTSRs and the site.",
    "rq": "Resume Quality as a value: the team's results less what a bubble team would be expected to do in the same "
          "games, per game. `rqi` ranks it.",
    "win_loss": "The Win/Loss rating: the team's record weighed by the records of the teams it played. Half of PCR's "
                "score with Resume Quality.",
    "tempo": "Basketball: the possessions the team would have in a 40-minute game against an average team.",
    "o_efg": "Basketball offense: effective field goal percentage (a made three counts as one and a half makes).",
    "o_tov": "Basketball offense: turnovers per 100 possessions (lower is better).",
    "o_orb": "Basketball offense: the share of its own misses the team rebounds.",
    "o_ftr": "Basketball offense: free throws attempted per 100 field goal attempts.",
    "d_efg": "Basketball defense: the effective field goal percentage it allows (lower is better).",
    "d_tov": "Basketball defense: the turnovers it forces per 100 possessions (higher is better).",
    "d_orb": "Basketball defense: the share of their own misses opponents rebound (lower is better).",
    "d_ftr": "Basketball defense: the free throws opponents attempt per 100 field goal attempts (lower is better).",
    "o_xpts": "Basketball: expected points per 100 possessions from the kinds of shots the team took.",
    "d_xpts": "Basketball: expected points per 100 possessions from the shots the team allowed (lower is better).",
    "net_xpts": "Basketball: o_xpts less d_xpts.",
    "xpts_games": "Basketball: the games expected points are counted over (those with play-by-play).",
    "game_control_games": "The games Game Control is averaged over.",
    "adj_sideout_pct": "Volleyball: the share of rallies the team would win receiving serve against an average serving "
                       "team. AdjO as a percentage.",
    "adj_opp_sideout_pct": "Volleyball: the share of rallies an average team would win receiving the team's serve "
                           "(lower is better). AdjD as a percentage.",
    "killshot_sets": "Volleyball: the sets killshots are counted over (those with every rally known).",
    "killshots_set": "Volleyball: killshots per set.",
    "conceded_set": "Volleyball: killshots conceded per set.",
    "killshot_ratio": "Volleyball: killshots for each one conceded; 1.0 is even.",
    "killshot_set_pct": "Volleyball: the percent of sets in which the team had a killshot.",
    "conceded_set_pct": "Volleyball: the percent of sets in which the team conceded a killshot.",
    "first_w": "Volleyball: sets won when the team had the set's first killshot.",
    "first_l": "Volleyball: sets lost when the team had the set's first killshot.",
    "opp_first_w": "Volleyball: sets won when the opponent had the set's first killshot.",
    "opp_first_l": "Volleyball: sets lost when the opponent had the set's first killshot.",
    "none_w": "Volleyball: sets won with no killshot by either team.",
    "none_l": "Volleyball: sets lost with no killshot by either team.",
    "first_killshot_win_pct": "Volleyball: the percent of sets the team won when it had the set's first killshot.",
    "sets_won": "Volleyball: sets won.",
    "sets_lost": "Volleyball: sets lost.",
    "set_scores": "Volleyball: each set's points, [home, away] (team_schedule(): [team, opponent]).",
    "set_score_probs": "Volleyball: the chance of each set score, home sets first: 3-0, 3-1, 3-2, 2-3, 1-3, 0-3.",
    "week": "Football: the week of the season; empty for a postseason game.",
    "postseason": "Football: True for a bowl or playoff game.",
    "pregame_margin": "The home team's projected margin going into the game, from the ratings both teams took into it "
                      "(a team's own in team_schedule()). For a game to come it is today's.",
    "opponent_score": "The opponent's score: points in football and basketball, sets won in volleyball.",
    "home_pts": "The home team's projected points.",
    "away_pts": "The away team's projected points.",

    # games and projections
    "line": "PEAR's line as text, favorite first: \"LSU -1.20\".",
    "spread": "PEAR's line as a number: the runs the home team is favored by (negative when the away team is).",
    "gqi": "Game quality, 1 to 10: higher for two good teams expected to play a close game.",
    "home_win_prob": "The home team's chance to win, 0 to 1. Before a game it is the pregame chance; on a play it "
                     "is the chance after that play.",
    "away_win_prob": "The away team's pregame chance to win, 0 to 1.",
    "team_win_prob": "This team's pregame chance to win, 0 to 1.",
    "win_prob": "This team's chance to win by the newest ratings, 0 to 1. For a finished game they already count its "
                "result: pregame_win_prob is the chance going in.",
    "pregame_win_prob": "The chance to win going into the game, from the ratings both teams took into it, 0 to 1: the "
                        "home team's in schedule(), the team's own in a game log.",
    "margin": "Projected home runs less away runs, from the ratings going in. In football, basketball and "
              "volleyball's game tables: the home team's projected margin from the newest ratings (a team's own in "
              "team_schedule()), in points (volleyball: points per set); `pregame_margin` is the one going into the "
              "game.",
    "total": "Projected runs of both teams together, from the ratings going in. In football, basketball and "
             "volleyball's game tables: both teams' projected points from the newest ratings; `pregame_total` is the "
             "one going into the game.",
    "media": "The TV and stream outlets showing the game: a list of outlet and media_type.",
    "home_other_division": "The division the home team is a member of when it is not this one (d1, d2, ...), else "
                           "empty.",
    "home_other_team": "The home team's name in that other division, else empty.",
    "away_other_division": "The division the away team is a member of when it is not this one (d1, d2, ...), else "
                           "empty.",
    "away_other_team": "The away team's name in that other division, else empty.",
    "outlet": "TV channel or stream.",
    "media_type": "Kind of outlet: tv, stream or radio.",
    "changes": "What changed about the game: added, removed, rescheduled, teams, site, final, score, called_off, "
               "box_score.",
    "changed_at": "When the change reached the API, UTC.",
    "form": "Form: the last 10 games' expected-run margin per game against what the ratings expected. Basketball and "
            "volleyball: the same over the last 10 games, in the rating's units.",
    "bats": "Form's offense half: expected runs scored per game above what the ratings expected, last 10 games.",
    "arms": "Form's pitching and defense half, last 10 games; higher is better.",
    "tto": "Time through the order: 1, 2, or 3 for the third time and later.",
    "value": "Run value of the plays (RE24), from the hitting side. In a game's `decisions`: the win probability the "
             "deciding team gained or lost on the call.",
    "xr_games": "Games with play-by-play, which xr and xra are added up over.",
    "ties": "Ties.",
    "days_since_last_outing": "Days from the pitcher's last outing to this game.",
    "score": "The final score as text, once played.",
    "result": "The result from this team's side: W or L (team_schedule(): with the score).",
    "team_score": 'Runs this team scored. Points in football and basketball, sets won in volleyball.',
    "opp_score": "Runs the opponent scored.",
    "home_score": "The home team's runs. On a play: the home team's runs after it. Points in football and basketball,"
                  " sets won in volleyball.",
    "away_score": "The away team's runs. On a play: the away team's runs after it.",
    "innings": "Innings played (a team's line: its runs inning by inning; a fielder: innings at the position, 20.2 "
               "is 20 innings and two outs).",
    "hits": "Hits.",
    "errors": "Errors.",
    "proj_runs": "The runs PEAR projected this team to score.",
    "proj_opp_runs": "The runs PEAR projected the opponent to score.",
    "team_pcr": "This team's PCR.",
    "opponent_pcr": "The opponent's PCR.",
    "opponent_rating_rank": "The opponent's rating rank.",
    "xr": "Expected runs: what the team's plate appearances and baserunning in the game are worth on average, "
          "whatever order they came in and however its balls in play fell.",
    "opp_xr": "The opponent's expected runs in the game.",
    "win_exp": "Postgame win expectancy, 0 to 1: how often the team would win a game with the plate appearances "
               "both teams had.",
    "excitement": "Excitement Index: every play's change in win probability added up, whichever way it went.",
    "game_control": "Game Control: the team's average win probability over a game (0 to 1; 0.5 is a coin flip all "
                    "game), or the average of that over its season.",
    "control_plus": "Control+: Game Control minus what an average team would have had in the same games, in "
                    "percentage points.",
    "projected_wins": "Projected end-of-season wins.",
    "projected_losses": "Projected end-of-season losses.",
    "projected_conf_wins": "Projected end-of-season conference wins.",
    "projected_conf_losses": "Projected end-of-season conference losses.",
    "projected_pcr": "Projected end-of-season PCR.",
    "projected_pcr_score": "Projected end-of-season PCR score.",
    "projected_rating": "The rating at the end of the simulated season.",
    "projected_resume_quality": "Resume Quality at the end of the simulated season.",
    "projected_sos": "Strength of schedule rank at the end of the simulated season.",
    "avg_wins": "Average wins over every simulated season.",
    "avg_losses": "Average losses over every simulated season.",
    "avg_conf_wins": "Average conference wins over every simulated season.",
    "avg_conf_losses": "Average conference losses over every simulated season.",
    "in_tournament": "True when the projection has the team in the national tournament field.",
    "field_prob": "The share of simulated seasons in which the team makes the tournament field, 0 to 1.",
    "seed": "The team's projected seed in its regional.",
    "is_host": "True when the team is projected to host a regional.",
    "regional": "The projected regional the team is placed in.",
    "regional_number": "The regional's number in the bracket.",
    "host": "The regional's host team.",
    "seed_1": "The regional's 1 seed.",
    "seed_2": "The regional's 2 seed.",
    "seed_3": "The regional's 3 seed.",
    "seed_4": "The regional's 4 seed.",
    "champion": "The national champion.",
    "runner_up": "The national runner-up.",
    "teams": "How many teams (conference_ratings(), tournament_history()); the teams a coach has been at "
             "(coaches()).",
    "mop": "The tournament's Most Outstanding Player.",
    "avg_rating": "The conference's average rating.",
    "median_rating": "The conference's median rating.",
    "best_team": "The conference's highest-rated team.",
    "best_team_rating": "That team's rating.",
    "best_pcr": "The best PCR in the conference.",
    "park": "Park factor: the runs per plate appearance the home park adds (positive) or takes away against a "
            "neutral park, with the quality of the teams that played there taken out.",

    # killshots, staff, lineups, team factors
    "killshots": "Killshots: innings in which the team scored two or more runs and its opponent did not score. "
                 "Volleyball: runs of five or more straight points inside a set (a longer run counts once).",
    "conceded": "Killshots the team's opponents had against it (volleyball: runs of five straight points allowed).",
    "kshot_ratio": "Killshots divided by killshots conceded.",
    "killshotpg": "Killshots per game.",
    "concededpg": "Killshots conceded per game.",
    "killshotwinpercent": "The winning percentage the team's killshot scoring for and against points to, 0 to 1.",
    "sp": "Starters: the runs per game the starting pitchers saved above an average team's starters, against an "
          "average opponent at a neutral park (strikeouts, walks, hit batters and home runs only). D1 baseball.",
    "rp": "Relievers: the same for the bullpen.",
    "wknd": "The same for the whole staff in weekend games.",
    "mid": "The same for the whole staff in midweek games.",
    "continuity": "Lineup continuity: the share of batting slots filled by the same hitter as in the team's "
                  "previous game.",
    "same_nine": "The share of the previous game's starting nine who start again.",
    "same_spot": "Of the hitters who start both games, the share batting in the same slot.",
    "ret_starts": "The share of last season's lineup starts that are back on this season's roster.",
    "ret_regulars": "How many of last season's nine most-started hitters are back.",
    "lineup_games": "The games the lineup numbers are measured on.",
    "obp": "On-base percentage: (H + BB + HBP) / PA.",
    "iso": "Isolated power: (TB - H) / AB.",
    "k_pct": "Strikeouts per plate appearance.",
    "free_rpg": "Free runs per game: the run value of what happens outside plate appearances (steals, caught "
                "stealing, pickoffs, wild pitches, passed balls, balks).",
    "success": "Success rate: the share of plate appearances that raised the team's run expectancy.",
    "net_success": "Success rate minus the success rate allowed.",
    "adj_success": "The success rate the offense would have against the division's average defense at a neutral "
                   "park.",
    "net_adj_success": "Adjusted success rate minus the adjusted success rate allowed.",
    "rpc": "Runs per scoring chance: runs per half-inning in which a runner reached second or third.",
    "havoc": "Havoc: the defense's strikeouts, double plays, caught stealing, pickoffs and runners thrown out, per "
             "opposing plate appearance.",
    "opp_havoc": "The same plays made against the team's own hitters and runners, per its plate appearance "
                 "(fewer is better).",
    "experience": "The roster's class year (Fr 1 to Gr 5), weighted by plate appearances and batters faced.",
    "eff_lineup": "The effective number of hitters: 9 when nine share the plate appearances evenly, more when "
                  "they are spread wider.",
    "eff_staff": "The effective number of pitchers, counted the same way from batters faced.",

    # players: who
    "pos": "Position. In a box score, every position played that game (\"CF/LF\"); in a lineup, the one "
           "started at.",
    "position": "Position.",
    "class": "Class year (Fr., So., Jr., Sr., Gr.).",
    "bats": "Bats: L, R or S.",
    "throws": "Throws: L or R.",
    "bats_throws": "Bats / throws.",
    "jersey": "Jersey number.",
    "height": "Height.",
    "weight": "Weight.",
    "hometown": "Hometown.",
    "high_school": "High school.",
    "previous_school": "The player's previous school.",
    "major": "Major.",
    "status": "How the player got onto next season's roster (returning, transfer, freshman or outside_d1); a game's "
              "status in changes() (scheduled, final, canceled, postponed or removed). In football, basketball and "
              "volleyball's schedule(), games() and team_schedule(): final, scheduled, canceled or postponed.",
    "last_team": "The player's last team.",
    "last_season": "The player's last season (coaches(): the coach's last season on a D1 staff).",
    "source": "Where the numbers come from: the school's official season stats, or PEAR's box scores (a team "
              "line: the site the box score was read from).",
    "box_games": "The games with a box score behind the numbers.",

    # hitting
    "g": "Games.",
    "gp": "Games played.",
    "gs": "Games started.",
    "pa": "Plate appearances.",
    "ab": "At-bats (a pitching line: at-bats against).",
    "r": "Runs (a pitching line: runs allowed).",
    "h": "Hits (a pitching line: hits allowed).",
    "2b": "Doubles.",
    "3b": "Triples.",
    "hr": "Home runs (a pitching line: allowed).",
    "rbi": "Runs batted in.",
    "tb": "Total bases.",
    "bb": "Walks (a pitching line: allowed).",
    "ibb": "Intentional walks.",
    "hbp": "Hit by pitch (a pitching line: batters hit).",
    "so": "Strikeouts.",
    "kl": "Strikeouts looking.",
    "sf": "Sacrifice flies.",
    "sh": "Sacrifice bunts.",
    "sb": "Stolen bases.",
    "cs": "Caught stealing.",
    "gdp": "Grounded into double plays.",
    "pick": "Times picked off.",
    "lob": "Left on base.",
    "fo": "Fly outs.",
    "go": "Ground outs.",
    "avg": "Batting average.",
    "ba": "Batting average.",
    "slg": "Slugging percentage.",
    "ops": "On-base plus slugging.",
    "order": "The row's place in the box score as printed.",
    "spot": "The batting-order spot the player hit in.",
    "starter": "True when the player started the game.",
    "slot": "Lineup slot, 1 to 9.",

    # player value
    "prv": "PEAR Run Value: runs better than an average player of the division per 100 plate appearances (a "
           "pitcher: per 100 batters faced). Hitters and pitchers are on one scale.",
    "re24": "Runs above average by run expectancy: the change in expected runs over the player's plate appearances, added "
            "up.",
    "wre24": "RE24 with each plate appearance's value adjusted for the opposing team, player and park.",
    "wpa": "Win probability added: how much the player's plays moved the team's chance to win, added up (1.0 is one "
           "win).",
    "pli": "The average leverage of the player's plate appearances (1.0 is an average situation).",
    "sr": "Success rate: the share of the player's plate appearances that raised run expectancy.",
    "pa_re24": "The plate appearances PRV and RE24 were measured on.",
    "pa_sr": "The plate appearances the success rate was measured on.",

    # pitching
    "ip": "Innings pitched (6.2 is six innings and two outs).",
    "er": "Earned runs.",
    "era": "Earned run average.",
    "whip": "Walks and hits per inning pitched.",
    "decision": "The pitcher's decision: W, L or S.",
    "wp": "Wild pitches.",
    "bk": "Balks.",
    "bf": "Batters faced.",
    "np": "Pitches thrown.",
    "role": "The pitcher's role in the game: starter; first_relief (first out of the bullpen); closer (the last "
            "pitcher of a win by 3 runs or fewer, or anyone credited with the save); middle_relief (any other "
            "relief). A staff member's role in staffs(): head or assistant.",
    "first_relief": "Appearances as the first pitcher out of the bullpen.",
    "middle_relief": "Appearances in middle relief.",
    "closer": "Appearances as the closer.",
    "pitches": "Pitches thrown (on a play: the pitches in the plate appearance).",
    "max_pitches": "The most pitches thrown in one game.",
    "back_to_back": "Outings on the day of, or the day after, the pitcher's last one.",
    "series_game": "For a start: the game of a series it was (1, 2 or 3) when the team played the opponent two or "
                   "more games in a row.",
    "estimated": "True when the box score has no pitch count and `pitches` is estimated from batters faced.",
    "outs": "Outs. A pitcher's outing: the outs the pitcher got. A fielder: the outs made while the player was at the position. "
            "run_expectancy(): the outs in the state.",
    "days_rest": "Days since the pitcher's last outing.",
    "won": "True when the team won.",
    "runs": "Runs the team scored (on a play: runs scored on it).",
    "runs_allowed": "Runs the team allowed.",
    "k9": "Strikeouts per nine innings.",
    "bb9": "Walks per nine innings.",
    "relief_apps": "Relief appearances.",
    "p_app": "Pitching appearances.",
    "p_gs": "Games started on the mound.",
    "p_w": "Pitching wins.",
    "p_l": "Pitching losses.",
    "p_sv": "Saves.",
    "p_cg": "Complete games.",
    "p_sho": "Shutouts.",
    "p_ip": "Innings pitched.",
    "p_ip_outs": "Outs recorded as a pitcher (innings x 3).",
    "p_bf": "Batters faced.",
    "p_ab": "At-bats against.",
    "p_h": "Hits allowed.",
    "p_r": "Runs allowed.",
    "p_er": "Earned runs allowed.",
    "p_bb": "Walks allowed.",
    "p_ibb": "Intentional walks issued.",
    "p_so": "Strikeouts by the pitcher.",
    "p_kl": "Strikeouts looking by the pitcher.",
    "p_2b": "Doubles allowed.",
    "p_3b": "Triples allowed.",
    "p_hr": "Home runs allowed.",
    "p_wp": "Wild pitches.",
    "p_hbp": "Batters hit.",
    "p_bk": "Balks.",
    "p_sfa": "Sacrifice flies allowed.",
    "p_sha": "Sacrifice bunts allowed.",
    "p_pitches": "Pitches thrown.",
    "p_strikes": "Strikes thrown.",
    "p_go": "Ground outs.",
    "p_fo": "Fly outs.",
    "p_ir": "Inherited runners.",
    "p_irs": "Inherited runners who scored.",
    "p_pk": "Pickoffs.",
    "p_era": "Earned run average.",
    "p_whip": "Walks and hits per inning pitched.",
    "p_baa": "Batting average against.",
    "p_prv": "PEAR Run Value as a pitcher: runs better than average per 100 batters faced.",
    "p_re24": "Runs saved by run expectancy over the batters faced.",
    "p_wre24": "Runs saved, adjusted for the opposing team, player and park.",
    "p_wpa": "Win probability added as a pitcher.",
    "p_pli": "The average leverage of the plate appearances pitched.",
    "p_gmli": "The average leverage on entering from the bullpen.",
    "p_sr": "The share of batters faced whose plate appearance did not raise run expectancy.",
    "p_sd": "Shutdowns: relief outings that added 0.06 or more of win probability.",
    "p_md": "Meltdowns: relief outings that lost 0.06 or more of win probability.",
    "p_npgs": "Pitches per start.",
    "p_npmax": "The most pitches in one game.",
    "p_110": "Starts of 110 or more pitches.",

    # fielding
    "po": "Putouts.",
    "a": "Assists.",
    "e": "Errors.",
    "fpct": "Fielding percentage.",
    "pct": "Fielding percentage.",
    "touches": "Plays whose text names the player's position while the player was at it.",
    "f_tc": "Total chances.",
    "f_po": "Putouts.",
    "f_a": "Assists.",
    "f_e": "Errors.",
    "f_fpct": "Fielding percentage.",
    "f_dp": "Double plays turned.",
    "f_sba": "Stolen bases allowed (catchers).",
    "f_csb": "Runners caught stealing (catchers).",
    "f_pb": "Passed balls.",
    "f_ci": "Catcher's interference.",

    # team season totals
    "rs": "Runs scored.",
    "ra": "Runs allowed.",
    "ha": "Hits allowed.",
    "hb": "Batters hit by the team's pitchers.",
    "pbb": "Walks allowed.",
    "kp9": "Strikeouts per nine innings.",
    "wp9": "Walks per nine innings.",
    "k_bb": "Strikeouts per walk.",

    # play-by-play
    "seq": "A play's number in its game, in order. In stats(): runs minus expected runs (xR) per game, mostly the "
           "order the events came in, which doesn't carry over.",
    "inning": "Inning.",
    "half": "top or bottom.",
    "text": "The play as the scorer wrote it.",
    "hitter": "The batter's name; blank on a play that isn't a plate appearance.",
    "hitter_id": "The batter's PEAR player id.",
    "pitcher": "The pitcher's name. In team_lineups(): the starting pitcher.",
    "pitcher_id": "The pitcher's PEAR player id.",
    "pre_play_first": "The runner on first before the play (a player id, or the name as printed).",
    "pre_play_second": "The runner on second before the play.",
    "pre_play_third": "The runner on third before the play.",
    "post_play_first": "The runner on first after the play.",
    "post_play_second": "The runner on second after the play.",
    "post_play_third": "The runner on third after the play.",
    "pre_play_outs": "Outs before the play.",
    "post_play_outs": "Outs after the play.",
    "valid": "True when the play's half-inning read cleanly (runners and outs add up).",
    "event": "What happened. A plate appearance: 1B, 2B, 3B, HR, K, BB, IBB, HBP, CI (catcher's interference), E "
             "(reached on an error), FC (fielder's choice), DP (double or triple play), SF, SH (sacrifice bunt), "
             "OUT (any other out). A baserunning play: SB, CS, PO (picked off), WP, PB, BK, DI (defensive "
             "indifference), RUN (any other advance, run or out on the bases). Blank on a substitution or a note.",
    "balls": "Balls in the count the last pitch was thrown on. Blank where the play text prints no pitches (most of D2 / D3 before "
             "2026).",
    "strikes": "Strikes in the count the last pitch was thrown on.",
    "pitch_sequence": "The pitches as the scorer printed them: B ball, K called strike, S swinging strike, F "
                      "foul, H hit by pitch. A ball put in play is not listed.",
    "contact": "A ball in play as the scorer described it: ground, fly, line, pop or bunt. Outs nearly always "
               "say; hits rarely do.",
    "fielders": "The fielders the play names, in the order written: a list of {pos, player_id, player}, the "
                "player whoever was at that position on that play.",
    "bases": "The runners on, first-second-third: \"100\" is a runner on first, \"011\" second and third.",
    "re": "Run expectancy: the runs an average team scores from this state to the end of the inning.",
    "plays": "The plays the number was measured on.",

    # box score game details
    "available": "True when the game has a stored box score.",
    "source_url": "The box score page the game was read from.",
    "box_score_url": "The school's box score page.",
    "expected": "Each side's expected runs (xR), by inning and in total, and postgame win expectancy.",
    "pregame": "PEAR's projection the morning of the game: line, win probability, projected runs.",
    "pregame_line": "PEAR's line the morning of the game.",
    "pregame_home_win_prob": "The home team's chance to win the morning of the game.",
    "pregame_home_runs": "The runs PEAR projected for the home team.",
    "pregame_away_runs": "The runs PEAR projected for the away team.",
    "pregame_total": "The total runs PEAR projected. Points in football, basketball and volleyball, from the ratings "
                     "both teams took into the game.",
    "pregame_before_game": "True when the pregame numbers come from the ratings as they stood before the game.",

    "through": "An intentional walk in `decisions`: the `seq` of the last play it is graded through.",
    "batters": "A pitching change in `decisions`: the batters the reliever faced.",
    "proj_home": "The runs PEAR projects for the home team, while the game has no score.",
    "proj_away": "The runs PEAR projects for the away team, while the game has no score.",
    "proj_total": "The total runs PEAR projects, while the game has no score.",
    "win_prob_pregame": "Where the game's win probability curve starts: the home team's chance before the first pitch.",
    "excitement_value": "Excitement Index: how much the win probability moved over the game.",
    "excitement_rank": "The game's rank by Excitement Index in its division's season.",
    "excitement_games": "The games ranked.",
    "decisions_total_home": "Win probability the home team gained or lost on its calls (see the `decisions` table).",
    "decisions_total_away": "Win probability the away team gained or lost on its calls (see the `decisions` table).",
    "where_venue_id": "PEAR venue id, the same for a park in every season.",
    "where_venue": "The ballpark.",
    "where_city": "The ballpark's city.",
    "where_state": "The ballpark's state.",
    "where_text": "Ballpark, city and state as one text.",

    # projected season
    "avg_pcr": "Average final PCR over the simulated seasons.",
    "pcr_range": "The 10th and 90th percentile of the final PCR over the simulated seasons.",
    "auto_pct": "Percent of simulated seasons the team gets its conference's automatic bid (0 to 100).",
    "at_large_pct": "Percent of simulated seasons the team gets an at-large bid (0 to 100).",
    "national_pct": "Percent of simulated seasons the team is a national seed (0 to 100).",
    "host_pct": "Percent of simulated seasons the team hosts a regional (0 to 100).",
    "rounds": "Percent of simulated seasons the team reaches each round: regional final, super regional, final eight, "
              "championship series, title.",
    "bid": "How the team makes the field in the projected season: automatic or at-large.",
    "exp_wins": "Projected wins, before the season.",
    "exp_losses": "Projected losses, before the season.",
    "exp_conf_wins": "Projected conference wins, before the season.",
    "exp_conf_losses": "Projected conference losses, before the season.",
    "proven_hitting": "Proven Production, hitting: last season's runs above average by the players on this roster.",
    "proven_hitting_rank": "Rank of proven_hitting in the division.",
    "proven_pitching": "Proven Production, pitching: last season's runs above average by the players on this roster.",
    "proven_pitching_rank": "Rank of proven_pitching in the division.",
    "last_division": "The division the player played in last season, when it is not this one.",
    "outside_naia": "Players who came from outside NAIA.",
    "kp7": "Strikeouts per seven innings.",
    "probability": "The chance of that many wins.",

    # tournament field
    "region": "The regional's name.",
    "format": "The regional's format, by the teams in it.",
    "size": "Teams in the region.",
    "bubble_out": "The region's first teams left out.",
    "pod_a_teams": "The teams in the region's first pod.",
    "pod_a_pod_type": "The first pod's format.",
    "pod_b_teams": "The teams in the region's second pod.",
    "pod_b_pod_type": "The second pod's format.",
    "round_2": "The chance to reach the second round.",
    "quarterfinals": "The chance to reach the quarterfinals.",
    "semifinals": "The chance to reach the semifinals.",
    "finals": "The chance to reach the final.",

    # coaches
    "title": "The coach's title as the school lists it.",
    "first_season": "The coach's first season on a D1 staff.",
    "head_seasons": "Seasons as a D1 head coach, 2014 on.",
    "head_wins": "Wins as a D1 head coach, 2014 on.",
    "head_losses": "Losses as a D1 head coach, 2014 on.",
    "best_rating_rank": "The best final rating rank of a team the coach was head coach of.",
    "head_team": "The team the coach is head coach of.",
    "tenures": "The coach's head coaching tenures: team, first and last season, record.",

    # returning production
    "roster_label": "The roster page the players were read from.",
    "players": "Players on the roster.",
    "returning": "Players back from last season's team.",
    "transfer": "Players who came from another D1 team.",
    "freshman": "Freshmen.",
    "outside_d1": "Players who came from outside D1.",
    "bb_pct": "Walks and hit batters per plate appearance.",
    "k": "Strikeouts.",
    "outside_d2": "Players who came from outside D2.",
    "outside_d3": "Players who came from outside D3.",
    "p_np": "Pitches thrown.",
    "raw_rating": "rTSR: a rating from this season's results alone, with no preseason projection in it.",
    "started": "True when the player started the game at the position.",
    "venue": "The ballpark.",
    "venue_id": "PEAR venue id, the same for a park in every season.",
    "xra": "Expected runs allowed: the opponents' xr.",
    "hit_raa": "Hitting runs above average last season by the players on this roster.",
    "hit_raa_ret": "The returners' part of `hit_raa`.",
    "hit_raa_tr": "The transfers' part of `hit_raa`.",
    "pitch_raa": "Pitching runs above average last season by the players on this roster.",
    "pitch_raa_ret": "The returners' part of `pitch_raa`.",
    "pitch_raa_tr": "The transfers' part of `pitch_raa`.",
    "ret_ab": "The share of last season's at-bats that return.",
    "ret_ip": "The share of last season's innings that return.",
    "added_ab": "At-bats transfers had last season, as a share of the team's.",
    "added_ip": "Innings transfers pitched last season, as a share of the team's.",
    "last_ab": "The team's at-bats last season.",
    "last_ip_outs": "The team's outs pitched last season.",

    # lookup
    "key": "A Lookup field's key: what a condition's `field` takes.",
    "label": "The field's name on the Lookup page.",
    "group": "ratings() and stats() in JUCO: the association the team plays in (NJCAA D1, NJCAA D2, NJCAA D3, CCCAA or "
             "NWAC). lookup_fields(): the field's group on the Lookup page.",
    "unit": "The field's unit: n (a count), a rate, runs, ...",
    "kind": "lookup_fields(): what the field describes: game, team or player. In a game's `decisions`: BUNT, IBB, STEAL, "
            "PINCH (a pinch hitter) or PEN (a pitching change).",
    "r_home": "Runs by the home team.",
    "r_away": "Runs by the away team.",
}

_SIDES = {"home": "The home team's", "away": "The away team's", "opponent": "The opponent's", "opp": "The opponent's",
          "team": "This team's"}
_FIELD = {"c": "catcher", "1b": "first base", "2b": "second base", "3b": "third base", "ss": "shortstop",
          "lf": "left field", "cf": "center field", "rf": "right field", "dh": "designated hitter", "p": "pitcher",
          "dp": "designated player"}
_ORDINAL = {1: "1st", 2: "2nd", 3: "3rd"}
_EXPECTED = {"xr": "expected runs (xR)", "win_exp": "postgame win expectancy", "innings": "expected runs inning by inning"}


def _lower(text: str) -> str:
    """A meaning as the tail of a sentence: its first letter lowered unless the first word is all capitals."""
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def meaning(name: str) -> Optional[str]:
    """What a column means: its entry, or one worked out from the name it is built on; None with neither."""
    name = str(name)
    if name in COLUMNS:
        return COLUMNS[name]
    if name.endswith("_rank") and (base := meaning(name[:-5])):
        return f"Rank in the division (1 is best) of `{name[:-5]}`: {_lower(base)}"
    if m := re.fullmatch(r"ranks_(hitting|pitching)_(\w+)_(rank|of)", name):
        what = "The player's rank" if m[3] == "rank" else "How many players were ranked"
        who = "hitters" if m[1] == "hitting" else "pitchers"
        return f"{what} in `{m[2]}` among the division's qualified {who} that season."
    if m := re.fullmatch(r"pos_(\w+)", name):
        return f"Starts at {_FIELD.get(m[1], m[1].upper())}."
    if m := re.fullmatch(r"slot_(\d)", name):
        return f"Starts batting {_ORDINAL.get(int(m[1]), m[1] + 'th')}."
    if (m := re.fullmatch(r"expected_(home|away)_(\w+)", name)) and m[2] in _EXPECTED:
        return f"{_SIDES[m[1]]} {_EXPECTED[m[2]]}."
    if m := re.fullmatch(r"(batting|pitching)_(\w+)", name):
        base = (meaning(f"p_{m[2]}") if m[1] == "pitching" else None) or meaning(m[2])
        if base:
            return f"From the player's {m[1]} line that game: {_lower(base)}"
    if name.startswith("d_") and (base := meaning(name[2:])):
        return f"Allowed by the team's pitching and defense (lower is better): {_lower(base)}"
    for prefix, whose in _SIDES.items():
        if name.startswith(prefix + "_") and (base := meaning(name[len(prefix) + 1:])):
            return f"{whose} `{name[len(prefix) + 1:]}`: {_lower(base)}"
    return None


def describe(of: Union[None, str, pd.DataFrame, Iterable[str]] = None) -> pd.DataFrame:
    """`column` and `meaning` for a table's columns (a DataFrame or a list of names), for every entry whose name or
    meaning contains a text, or for the whole dictionary (None)."""
    if of is None:
        names = list(COLUMNS)
    elif isinstance(of, str):
        text = of.casefold()
        names = [c for c, m in COLUMNS.items() if text in c or text in m.casefold()]
        if of not in names and meaning(of):
            names.insert(0, of)
    else:
        names = [str(c) for c in (of.columns if isinstance(of, pd.DataFrame) else of)]
    return pd.DataFrame({"column": names, "meaning": [meaning(c) or "" for c in names]})
