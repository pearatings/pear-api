"""Who starts, who closes, and who pitched on no rest. Pro tier, 1 call."""
from pearatings import Pear

TEAM, SEASON = "LSU", 2026
pear = Pear()

usage = pear.team_pitching_usage(TEAM, SEASON)
pitchers, outings = usage["pitchers"], usage["outings"]

print(f"{TEAM} {SEASON} staff, by role:")
print(pitchers[["player", "g", "gs", "first_relief", "middle_relief", "closer", "ip", "pitches", "max_pitches",
                "back_to_back"]].to_string(index=False))

weekend = outings[outings["series_game"].notna()]
print("\nSeries starts by game of the series:")
print(weekend.groupby(["player", "series_game"]).size().unstack(fill_value=0).to_string())

no_rest = outings[(outings["role"] != "starter") & (outings["days_rest"] <= 1)]
print(f"\nRelief outings on one day of rest or less: {len(no_rest)}")
print(no_rest.groupby("player")["pitches"].agg(outings="size", avg_pitches="mean").round(1)
      .sort_values("outings", ascending=False).head(6).to_string())

print("\nCalls left this month:", pear.calls_left)
