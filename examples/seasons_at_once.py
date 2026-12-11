"""Six seasons of team numbers in one table: a list of seasons is one call per season. Free tier, 6 calls."""
from pearatings import Pear

pear = Pear()

stats = pear.stats(range(2021, 2027))                       # stacked, with a `season` column
print(stats.attrs["seasons"], stats.shape)

rating = stats.pivot(index="team", columns="season", values="rating")
jump = (rating[2026] - rating[2025]).dropna().sort_values(ascending=False)
print("\nBiggest rating gains, 2025 to 2026:")
print(jump.head(5).round(2).to_string())

print("\nMost seasons in the top 16 of PCR:")
print(stats[stats["pcr"] <= 16].groupby("team").size().sort_values(ascending=False).head(8).to_string())

print("\nCalls left this month:", pear.calls_left)
