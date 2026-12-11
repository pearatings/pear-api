"""A team's hitters by count, and its pitchers' ground / fly mix, from each play's event, count and contact.
Pro tier, 1 call (a team's whole season of plays)."""
from pearatings import Pear

TEAM, SEASON = "LSU", 2026
pear = Pear()

plays = pear.team_play_by_play(TEAM, SEASON)
pa = plays[plays["hitter_id"].notna() & plays["event"].notna()]
batting = pa[pa["team"] == TEAM]                             # `team` is the team at bat
HITS = ["1B", "2B", "3B", "HR"]

counted = batting[batting["balls"].notna()]
print(f"{TEAM} hitters by the count the plate appearance ended on ({len(counted)} of {len(batting)} have a count):")
by_count = counted.groupby(["balls", "strikes"])["event"].agg(
    pa="size", hits=lambda e: e.isin(HITS).sum(), k=lambda e: (e == "K").sum(), bb=lambda e: e.isin(["BB", "IBB"]).sum())
print(by_count.to_string())

print(f"\nPitches per plate appearance: {batting['pitches'].mean():.2f}")
first = counted[counted["pitch_sequence"].notna()]["pitch_sequence"].str[0]
print(f"First pitch taken for a ball: {(first == 'B').mean():.0%}")

pitching = pa[(pa["team"] != TEAM) & pa["contact"].notna()]
mix = pitching.groupby("pitcher")["contact"].value_counts().unstack(fill_value=0)
mix = mix[mix.sum(axis=1) >= 60]
print("\nGround ball share of balls in play, pitchers with 60 or more:")
print((mix["ground"] / mix.sum(axis=1)).sort_values(ascending=False).round(3).to_string())

print("\nCalls left this month:", pear.calls_left)
