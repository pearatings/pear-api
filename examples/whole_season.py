"""A division's whole season in two calls: every pitching line, and every play. Pro tier, 2 calls.
The plays are a 32 MB download for a D1 season (850,000 rows, about 400 MB as a DataFrame)."""
from pearatings import Pear

SEASON = 2026
pear = Pear()

pitching = pear.season_box_scores(SEASON, tables="pitching")["pitching"]
print(f"{pitching['game_id'].nunique():,} games, {len(pitching):,} pitching lines")
print(pitching.groupby("role").agg(lines=("ip", "size"), pitches=("np", "mean"), strikeouts=("so", "mean")).round(1))

plays = pear.season_play_by_play(SEASON)
pa = plays[plays["hitter_id"].notna() & plays["event"].notna() & plays["balls"].notna()]
HITS = ["1B", "2B", "3B", "HR"]
print(f"\n{len(plays):,} plays; D1 results by count, {len(pa):,} plate appearances with one:")
print(pa.groupby(["balls", "strikes"])["event"].agg(
    pa="size", hit=lambda e: e.isin(HITS).mean(), k=lambda e: (e == "K").mean(),
    bb=lambda e: e.isin(["BB", "IBB"]).mean()).round(3).to_string())

print("\nCalls left this month:", pear.calls_left)
