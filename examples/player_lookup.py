"""Find a player by name and team, then the player's seasons; and a season's leaders. Plus tier, 3 calls."""
from pearatings import Pear

pear = Pear()

player_id = pear.find_player("Jared Jones", team="LSU", season=2025)      # the roster: 1 call
player = pear.player(player_id)
print(player["player"], player_id, player["bio"].get("pos"), player["bio"].get("class"))
print(player["seasons"][["season", "team", "gp", "pa", "avg", "obp", "slg", "hr", "prv"]].to_string(index=False))

leaders = pear.players(2026, sort="prv", conferences=["SEC"], limit=10)
print("\nSEC hitters by PEAR Run Value, 2026:")
print(leaders[["rank", "player", "team", "pa", "ops", "hr", "prv", "wpa"]].to_string(index=False))

print()
print(pear.columns(["prv", "wpa", "pli"]).to_string(index=False))                # what those columns mean: no call
print("\nCalls left this month:", pear.calls_left)
