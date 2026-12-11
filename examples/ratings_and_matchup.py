"""Top 10 by rating, one matchup, and a day's games with PEAR's lines. Free tier, 3 calls."""
from pearatings import Pear

pear = Pear()

ratings = pear.ratings()
print(f"Ratings as of {ratings.attrs.get('date')}")
print(ratings.sort_values("rating", ascending=False).head(10)[["team", "conference", "rating", "pcr"]].to_string(index=False))

game = pear.matchup("Florida", "LSU")                       # away team first, then the home team
print(f"\nFlorida at LSU: {game['line']}, LSU wins {game['home_win_prob']:.0%} of the time")

games = pear.games("2026-04-18")
closest = games.assign(edge=(games["home_win_prob"] - 0.5).abs()).sort_values("edge").head(5)
print("\nThe five closest games of 2026-04-18:")
print(closest[["away_team", "home_team", "line", "home_win_prob", "gqi", "score"]].to_string(index=False))

print("\nCalls left this month:", pear.calls_left)
