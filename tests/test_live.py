"""Calls every client method against a running API. Skipped unless PEAR_API_KEY and PEAR_API_URL are set:
    PEAR_API_KEY='...' PEAR_API_URL=http://127.0.0.1:8001 pytest -m live
Uses 2026 data, so some calls need that season on the server."""
import os

import pandas as pd
import pytest

from pearatings import NotFoundError, Pear

pytestmark = [pytest.mark.live,
              pytest.mark.skipif(not (os.environ.get("PEAR_API_KEY") and os.environ.get("PEAR_API_URL")),
                                 reason="needs PEAR_API_KEY and PEAR_API_URL")]


@pytest.fixture(scope="module")
def pear():
    return Pear()


def frame(df, min_rows=1):
    assert isinstance(df, pd.DataFrame) and len(df) >= min_rows, df
    assert all(c == c.lower() and "." not in c and " " not in c for c in df.columns), list(df.columns)
    return df


def test_teams_and_ratings(pear):
    assert {"team", "rating", "pcr", "conference"} <= set(frame(pear.ratings(), 250).columns)
    frame(pear.ratings(sport="softball", division="d3"), 100)
    assert frame(pear.preseason(2027)).iloc[0]["team"]
    frame(pear.preseason(2005))
    with pytest.raises(NotFoundError):
        pear.preseason(1990)
    assert {"team", "rating", "rating_rank"} <= set(frame(pear.stats(2026), 250).columns)
    frame(pear.stats(2026, sport="baseball", division="naia"))
    assert "k_bb" in frame(pear.season_totals(2026), 250).columns
    assert "LSU" in pear.teams()
    assert list(frame(pear.combined_ratings(), 1000).columns) == ["team", "calibrated_rating", "division"]
    assert pear.logo("lsu").startswith(b"\x89PNG")
    assert pear.logo("Oklahoma", sport="softball", variant="dark").startswith(b"\x89PNG")
    assert pear.conference_logo("SEC").startswith(b"\x89PNG")
    assert frame(pear.team_info(), 250)["color"].notna().all()
    assert "avg_rating" in frame(pear.conference_ratings(2026), 20).columns
    assert "team" in frame(pear.park_factors(2025), 250).columns


def test_added_in_1_4(pear):
    pre = frame(pear.pregame(2026), 5000)
    assert {"home_win_prob", "margin", "total"} <= set(pre.columns)
    assert len(frame(pear.games(team="lsu", season=2026), 50)) < 80
    assert {"wins", "xr", "opp_h"} <= set(frame(pear.team_splits(2026, opponent_rank=50), 200).columns)
    frame(pear.player_splits(2026, side="pitching", team="lsu", start="2026-04-01"), 10)
    assert len(frame(pear.times_through_order(2026, team="LSU"))) == 6
    logs = frame(pear.season_game_logs(2026), 15000)
    log = frame(pear.team_game_log("LSU", 2026))
    assert set(log.columns) <= set(logs.columns) and (logs["team"] == "LSU").sum() == len(log)
    frame(pear.season_pitching_outings(2026, sport="softball", division="d3"), 5000)
    frame(pear.season_fielding(2026, division="d2"), 50000)
    frame(pear.returning(sport="softball"), 200)
    frame(pear.daily_ratings("2025-04-10", division="d3"), 200)
    assert pear.changes("2026-01-01", 2026).attrs["complete"] is False
    game = pear.preview(log["game_id"].dropna().iloc[30])
    assert game["finished"] and len(game["home"]["recent_starts"]) and 0 < game["projection"]["home_win_prob"] < 1
    tables = [pre, logs, pear.team_splits(2026), pear.player_splits(2026), pear.times_through_order(2026),
              pear.schedule(2026), pear.stats(2026), pear.returning(division="d2")]
    blank = {c for t in tables for c, m in zip(*pear.columns(t).to_numpy().T) if not m}
    assert not blank, blank


def test_projections(pear):
    games = frame(pear.games("2026-04-18"), 50)
    assert {"home_team", "away_team", "home_win_prob", "line", "gqi", "neutral", "date"} <= set(games.columns)
    assert games["home_win_prob"].between(0, 1).all()
    frame(pear.games(conference="SEC"), 0)
    assert {"spread", "line", "conference_game"} <= set(frame(pear.schedule(2026), 5000).columns)
    m = pear.matchup("lsu", "Florida")
    assert 0 < m["home_win_prob"] < 1 and abs(m["home_win_prob"] + m["away_win_prob"] - 1) < 0.001
    schedule = frame(pear.team_schedule("LSU", 2026), 50)
    assert schedule.attrs["team"] == "LSU" and set(schedule["location"]) <= {"home", "away", "neutral"}
    w = pear.simulate_wins("LSU", rating=7.0)
    assert abs(frame(w["distribution"])["probability"].sum() - 1) < 0.02   # rounded to 0.1%
    assert {"team", "projected_wins", "projected_pcr", "field_prob"} <= set(frame(pear.projections(), 250).columns)
    assert "projected_wins" in frame(pear.projections(division="d2"), 100).columns
    assert frame(pear.team_game_log("LSU", 2026), 50)["xr"].notna().sum() > 40


def test_team_names(pear):
    with pytest.raises(NotFoundError, match='Did you mean "Mississippi St."'):
        pear.team_game_log("Mississippi State", 2026)
    assert len(pear.roster("texas a&m", 2026)) > 20


def test_players(pear):
    assert len(frame(pear.players(2026))) == 200
    hitters = frame(pear.players(2026, limit=250), 250)
    assert len(hitters) == 250 and hitters.attrs["total"] > 250
    assert pear.players().attrs["season"] == pear.players(limit=1).attrs["latest_season"]
    frame(pear.players(2026, side="pitching", sort="p_era", order="asc", conferences=["SEC"], sport="softball"))
    roster = frame(pear.roster("LSU", 2026), 20)
    p = pear.player(roster["player_id"].dropna().iloc[0])
    frame(p["games"])
    assert p["player"] and "player" in frame(pear.player_search("dawson park")).columns
    frame(pear.returning(), 200)
    frame(pear.portal(team="LSU"))


def test_box_scores(pear):
    game_id = pear.games("2026-04-18")["game_id"].iloc[0]
    box = pear.box_score(game_id)
    assert box["game"]["home"]["team"] and len(frame(box["batting"])) > 15
    assert "home_win_prob" in frame(pear.play_by_play(game_id), 40).columns
    assert set(pear.game(game_id)) == {"game", "batting", "pitching", "teams", "plays"}
    season = pear.team_box_scores("LSU", 2026)
    assert {"home_team", "home_score"} <= set(frame(season["games"], 50).columns)
    frame(pear.team_play_by_play("LSU", 2026), 3000)
    assert len(frame(pear.run_expectancy(2026), 24)) == 24


def test_history_and_lookup(pear):
    assert "rating" in frame(pear.history("LSU"), 20).columns
    assert {"team", "season", "rating"} <= set(frame(pear.history(), 5000).columns)
    assert "season" in frame(pear.tournament_history()).columns
    frame(pear.tournament_history(sport="softball"))
    assert {"kind", "key"} <= set(frame(pear.lookup_fields()).columns)
    rows = frame(pear.lookup(2026, conditions=[{"kind": "team", "field": "R", "op": ">=", "value": 25,
                                                "scope": "either"}]))
    assert rows.attrs["total"] >= len(rows) and {"home_team", "home_score", "r_home", "r_away"} <= set(rows.columns)
    assert "hr" in frame(pear.lookup(2026, mode="players", team="LSU", limit=10)).columns
    day = frame(pear.daily_ratings("2024-04-15"), 290)
    lsu = frame(pear.team_daily_ratings("LSU", 2024), 100)
    assert day.attrs["date"] == "2024-04-15" and "rating" in lsu.columns


def test_coaches_and_tournaments(pear):
    coaches = frame(pear.coaches(), 1000)
    jay = coaches[coaches["coach"] == "Jay Johnson"].iloc[0]
    assert jay["head_team"] == "LSU" and jay["head_wins"] > 100 and len(jay["tenures"]) >= 2
    assert (coaches["head_seasons"] > 0).sum() > 300 and (coaches["head_seasons"] == 0).sum() > 3000
    assert len(frame(pear.coaches(team="lsu"), 10)) < 100
    head = frame(pear.head_coaches(2026), 290)
    assert {"season", "team", "coach", "wins", "losses", "rating_rank"} <= set(head.columns)
    assert len(pear.head_coaches(2026, team="LSU")) == 1
    staff = frame(pear.staffs(2026, team="lsu"), 5)
    assert set(staff["season"]) == {2026} and set(staff["team"]) == {"LSU"}
    frame(pear.tournament_outlook()["regionals"], 16)
    frame(pear.tournament_outlook(division="d2")["regions"], 8)
    probs = pear.conference_tournament_probs("SEC")
    assert frame(probs["teams"])[probs["columns"]].max().max() <= 1



def test_account(pear):
    account = pear.account()
    assert "plan" in account and "includes" in account
