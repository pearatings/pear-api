"""Fielding by position, and who fielded every ball in play. Pro tier, 2 calls."""
from pearatings import Pear

TEAM, SEASON = "LSU", 2026
pear = Pear()

fielding = pear.team_fielding(TEAM, SEASON)
print(f"{TEAM} {SEASON}, players with 100 or more innings at a position:")
print(fielding[fielding["outs"] >= 300][["player", "pos", "g", "gs", "innings", "touches", "po", "a", "e", "fpct"]]
      .to_string(index=False))

plays = pear.team_play_by_play(TEAM, SEASON)
named = plays[plays["team"] != TEAM].explode("fielders").dropna(subset=["fielders"])   # one row per fielder named
named = named.assign(pos=named["fielders"].str["pos"], fielder=named["fielders"].str["player"])
first = named.drop_duplicates(["game_id", "seq"])                                      # the first fielder to touch it

print("\nGround balls first fielded, by player:")
ground = first[first["contact"] == "ground"]
print(ground.groupby(["fielder", "pos"]).size().sort_values(ascending=False).head(8).to_string())

errors = named[named["event"] == "E"]
print(f"\nPlays scored as an error: {errors[['game_id', 'seq']].drop_duplicates().shape[0]}")

print("\nCalls left this month:", pear.calls_left)
