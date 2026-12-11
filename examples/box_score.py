"""Find a game by team and date, then its lineups, pitcher roles and biggest play. Pro tier, 2 calls."""
from pearatings import Pear

pear = Pear()

game_id = pear.find_game("LSU", "2026-04-18")               # game=1 or 2 on a doubleheader day
game = pear.game(game_id)                                   # box score and play-by-play together
line = game["game"]
print(f"{line['away']['team']} {line['away']['score']}, {line['home']['team']} {line['home']['score']} ({line['date']})")

lineups = game["lineups"]
print("\nStarting lineups:")
print(lineups.pivot(index="slot", columns="side", values="player").to_string())

print("\nPitchers and their roles:")
print(game["pitching"][["side", "player", "role", "ip", "h", "er", "bb", "so", "np"]].to_string(index=False))

plays = game["plays"]
swing = plays["home_win_prob"].diff().abs()
biggest = plays.loc[swing.idxmax()]
print(f"\nBiggest play ({swing.max():.0%} of win probability), inning {biggest['inning']} {biggest['half']}:")
print(" ", biggest["text"])

print("\nCalls left this month:", pear.calls_left)
