"""One team's season: results against PEAR's pregame chance, and its record by month. Free tier, 1 call."""
import pandas as pd

from pearatings import Pear

TEAM, SEASON = "LSU", 2026
pear = Pear()

games = pear.team_schedule(TEAM, SEASON)
played = games[games["home_score"].notna()].copy()
played["won"] = played["result"].str.startswith("W")
played["month"] = pd.to_datetime(played["date"]).dt.strftime("%B")

print(f"{TEAM} {SEASON}: {played['won'].sum()}-{(~played['won']).sum()}, "
      f"{played['team_win_prob'].sum():.1f} wins expected before the games")
print(played.groupby("month", sort=False).agg(games=("won", "size"), wins=("won", "sum"),
                                              expected=("team_win_prob", "sum")).round(1))

upsets = played[~played["won"]].sort_values("team_win_prob", ascending=False).head(3)
print("\nIts three most surprising losses:")
print(upsets[["date", "opponent", "location", "result", "team_win_prob"]].to_string(index=False))

print("\nCalls left this month:", pear.calls_left)
