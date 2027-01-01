"""Offline tests: no network, the HTTP session is replaced by a fake that records requests."""
import json
import warnings

import pandas as pd
import pytest

from pearatings import APIError, AuthenticationError, NotFoundError, Pear, PearError, RateLimitError, TierError
from pearatings.client import _DECISION_COLUMNS, _FULL_GAME_COLUMNS, _SCHEDULE_COLUMNS, _box_tables, _name


class FakeResponse:
    def __init__(self, status=200, body=None, content=b"", headers=None):
        self.status_code, self._body, self.content, self.headers = status, body, content, headers or {}
        self.text, self.reason = json.dumps(body), "reason"

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


class FakeSession:
    def __init__(self, response):
        self.response, self.calls, self.headers = response, [], {}

    def request(self, method, url, params=None, json=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "json": json})
        return self.response


class Routes(FakeSession):
    """Answers by path: {"baseball/d1/teams": body or FakeResponse or a function of the call}. An unknown path
    is a 404."""

    def __init__(self, routes):
        super().__init__(None)
        self.routes = routes

    def request(self, method, url, params=None, json=None, timeout=None):
        super().request(method, url, params, json, timeout)
        answer = self.routes.get(url.split("/v1/", 1)[1], FakeResponse(404, {"detail": "not found"}))
        if callable(answer):
            answer = answer(self.calls[-1])
        return answer if isinstance(answer, FakeResponse) else FakeResponse(body=answer)

    def paths(self):
        return [c["url"].split("/v1/", 1)[1] for c in self.calls]


def client(response, **kwargs):
    pear = Pear(api_key="k", base_url="http://api.test/", **kwargs)
    pear.session = response if isinstance(response, FakeSession) else FakeSession(response)
    return pear


def test_key_required(monkeypatch):
    monkeypatch.delenv("PEAR_API_KEY", raising=False)
    with pytest.raises(AuthenticationError):
        Pear()
    monkeypatch.setenv("PEAR_API_KEY", "from-env")
    assert Pear().session.headers["X-API-Key"] == "from-env"


def test_base_url_from_env(monkeypatch):
    monkeypatch.setenv("PEAR_API_URL", "http://127.0.0.1:8001/")
    assert Pear(api_key="k").base_url == "http://127.0.0.1:8001"


def test_one_name_per_thing():
    assert [_name(c) for c in ("Team", "power_rating", "Rating", "tsr", "PRR", "tsr_rank", "Conference", "Season",
                               "PCR", "PCR_Score", "GQI", "PEAR", "Spread", "Date", "is_conference_game", "K/BB",
                               "2B", "stats.HR", "home.team", "expected.home.xR", "home_wp", "year", "Round 2")] == [
        "team", "rating", "rating", "rating", "rating_rank", "rating_rank", "conference", "season", "pcr",
        "pcr_score", "gqi", "line", "spread", "date", "conference_game", "k_bb", "2b", "hr", "home_team",
        "expected_home_xr", "home_win_prob", "season", "round_2"]


def test_table_has_one_set_of_names_and_iso_dates():
    body = {"teams": [{"Team": "LSU", "power_rating": 6.1, "PCR": 4, "Conference": "SEC"}], "date": "May 1, 2027",
            "count": 1}
    pear = client(FakeResponse(body=body))
    df = pear.ratings(sport="softball", division="d2")
    assert list(df.columns) == ["team", "rating", "pcr", "conference"] and df.loc[0, "team"] == "LSU"
    assert df.attrs == {"date": "2027-05-01", "count": 1}
    assert pear.session.calls[0]["url"] == "http://api.test/v1/softball/d2/ratings"
    games = client(FakeResponse(body={"games": [{"Date": "2026-04-18", "PEAR": "LSU -1.2", "GQI": 9.1,
                                                 "Location": "Neutral", "home_win_prob": 0.6}],
                                      "date": "April 18th, 2026"})).games("2026-04-18")
    assert games.iloc[0].dropna().to_dict() == {"date": "2026-04-18", "line": "LSU -1.2", "gqi": 9.1, "neutral": True,
                                       "home_win_prob": 0.6}
    assert games.attrs["date"] == "2026-04-18"


def test_none_params_are_dropped_and_names_are_escaped():
    pear = client(FakeResponse(body={"games": [{"date": "2026-02-13", "venue": "home", "runs": 3, "opp_runs": 1}]}))
    log = pear.team_game_log("Texas A&M")
    assert pear.session.calls[0]["url"].endswith("/v1/baseball/d1/team/Texas%20A%26M/game-log")
    assert list(log.columns) == ["date", "location", "team_score", "opp_score"]
    pear.games(date=None, team="LSU")
    assert pear.session.calls[1]["params"] == {"team": "LSU"}
    pear.games(__import__("datetime").date(2026, 4, 18))
    assert pear.session.calls[2]["params"] == {"date": "2026-04-18", "season": 2026}


def test_team_schedule_is_one_table():
    body = {"team_name": "LSU", "data_date": "June 23, 2026",
            "schedule": [{"date": "2026-02-13T00:00:00", "location": "Home", "pear": "LSU -7.8", "gqi": 5.2,
                          "opponent_tsr": 218, "is_conference_game": False}]}
    pear = client(FakeResponse(body=body))
    df = pear.team_schedule("LSU", 2026)
    assert df.iloc[0].dropna().to_dict() == {"date": "2026-02-13", "location": "home", "line": "LSU -7.8", "gqi": 5.2,
                                    "opponent_rating_rank": 218, "conference_game": False}
    assert df.attrs == {"team": "LSU", "date": "2026-06-23"}
    assert pear.session.calls[0]["json"] == {"team_name": "LSU", "season": 2026}


def test_matchup_probabilities_are_zero_to_one():
    body = {"spread": 0.09, "formatted_spread": "Florida -0.09", "home_win_prob": 50.72, "away_win_prob": 49.28,
            "game_quality": 9.9, "home_pr": 5.46, "away_pr": 6.17}
    assert client(FakeResponse(body=body)).matchup("LSU", "Florida") == {
        "spread": 0.09, "line": "Florida -0.09", "home_win_prob": 0.5072, "away_win_prob": 0.4928, "gqi": 9.9,
        "home_rating": 5.46, "away_rating": 6.17}
    sim = client(FakeResponse(body={"team_name": "LSU", "data_date": "January 01, 2027", "expected_wins": 38.6,
                                    "distribution": [{"wins": 38, "probability": 60.0},
                                                     {"wins": 39, "probability": 40.0}]})).simulate_wins("LSU")
    assert sim["team"] == "LSU" and sim["date"] == "2027-01-01"
    assert sim["distribution"]["probability"].tolist() == [0.6, 0.4]
    probs = client(FakeResponse(body={"conference": "SEC", "columns": ["Round 2", "Champion"], "seedRatings": {},
                                      "teams": [{"Team": "LSU", "Round 2": 100.0, "Champion": 18.5}]})
                   ).conference_tournament_probs("SEC")
    assert probs["columns"] == ["round_2", "champion"] and "seed_ratings" in probs
    assert probs["teams"].iloc[0].to_dict() == {"team": "LSU", "round_2": 1.0, "champion": 0.185}


def test_a_misspelled_team_is_corrected_and_an_unknown_one_gets_suggestions():
    teams = {"teams": ["LSU", "Mississippi St.", "Mississippi Val.", "Texas A&M"]}

    def roster(call):
        known = call["params"]["team"] in teams["teams"]
        return {"players": [{"player": "x"}] if known else [], "team": call["params"]["team"]}

    pear = client(Routes({"baseball/d1/teams": teams, "baseball/d1/roster": roster}))
    assert len(pear.roster("texas a & m", 2026)) == 1
    assert [c["params"].get("team") for c in pear.session.calls] == ["texas a & m", None, "Texas A&M"]
    with pytest.raises(NotFoundError) as e:
        pear.roster("Mississippi State", 2026)
    assert 'Did you mean "Mississippi St."' in str(e.value) and e.value.status_code == 404
    assert pear.session.paths().count("baseball/d1/teams") == 1   # the list is fetched once per client
    assert pear.roster("LSU", 2026).loc[0, "player"] == "x"       # a right name costs no extra call
    before = len(pear.session.calls)
    assert pear.roster("LSU", 2026) is not None and len(pear.session.calls) == before + 1


def test_a_real_team_with_no_data_is_not_an_error():
    pear = client(Routes({"baseball/d1/teams": {"teams": ["LSU"]}, "baseball/d1/roster": {"players": []}}))
    assert pear.roster("LSU", 2009).empty


def test_matchup_checks_both_names():
    def matchup(call):
        ok = {call["json"]["away_team"], call["json"]["home_team"]} <= {"LSU", "Florida"}
        return {"spread": 1.0, "home_win_prob": 55.0} if ok else FakeResponse(404, {"detail": "Team not found"})

    pear = client(Routes({"baseball/d1/teams": {"teams": ["LSU", "Florida", "Florida St."]},
                          "baseball/d1/matchup": matchup}))
    assert pear.matchup("lsu", "florida")["home_win_prob"] == 0.55
    with pytest.raises(NotFoundError) as e:
        pear.matchup("LSU", "Florida Gators")
    assert '"Florida Gators"' in str(e.value) and "Did you mean" in str(e.value)


def test_players_default_is_one_call_of_200_and_none_fetches_all():
    pages = [{"total": 3, "players": [{"n": 1}, {"n": 2}]}, {"total": 3, "players": [{"n": 3}]}]

    class Paging(FakeSession):
        def request(self, *a, **k):
            super().request(*a, **k)
            return FakeResponse(body=dict(pages[len(self.calls) - 1]))

    pear = client(Paging(None))
    df = pear.players(season=2026, conferences=["SEC", "ACC"], limit=None)
    assert df["n"].tolist() == [1, 2, 3]
    assert pear.session.calls[0]["params"]["conferences"] == "SEC,ACC"
    assert pear.session.calls[1]["params"]["offset"] == 2
    pear = client(FakeResponse(body={"total": 900, "season": 2026, "players": [{"HR": 1}] * 200}))
    df = pear.players(2026, sort="p_era")
    assert len(df) == 200 and len(pear.session.calls) == 1 and list(df.columns) == ["hr"]
    assert pear.session.calls[0]["params"]["limit"] == 200 and pear.session.calls[0]["params"]["sort"] == "p_ERA"


def test_players_default_season_is_the_newest_with_stats():
    def players(call):
        if call["params"].get("season") == 2026:
            return {"total": 1, "season": 2026, "latest_season": 2026, "players": [{"player": "x"}]}
        return {"total": 0, "season": 2027, "latest_season": 2026, "players": []}

    pear = client(Routes({"baseball/d1/players": players}))
    df = pear.players()
    assert len(df) == 1 and df.attrs["season"] == 2026
    assert [c["params"].get("season") for c in pear.session.calls] == [None, 2026]


@pytest.mark.parametrize("status,error", [(401, AuthenticationError), (403, AuthenticationError), (404, NotFoundError),
                                          (429, RateLimitError)])
def test_http_errors(status, error):
    with pytest.raises(error) as e:
        client(FakeResponse(status=status, body={"detail": "nope"})).ratings()
    assert e.value.status_code == status and "nope" in str(e.value)


def test_bad_division_fails_before_any_request():
    pear = client(FakeResponse(body={}))
    with pytest.raises(ValueError):
        pear.ratings(sport="softball", division="naia")
    with pytest.raises(ValueError):
        pear.ratings(sport="softball", division="juco")
    with pytest.raises(ValueError):
        pear.history(division="d2")   # every team at once is D1 only
    assert pear.session.calls == []


def test_logo_returns_bytes():
    assert client(FakeResponse(content=b"\x89PNG")).logo("LSU") == b"\x89PNG"


def test_per_minute_limit_is_waited_on_and_the_call_sent_again(monkeypatch):
    slept = []
    monkeypatch.setattr("pearatings.client.time.sleep", slept.append)
    answers = [FakeResponse(429, {"detail": "Rate limit: 10 requests per minute"}, headers={"Retry-After": "17"}),
               FakeResponse(body={"teams": [{"Team": "LSU"}]})]

    class Limited(FakeSession):
        def request(self, *a, **k):
            super().request(*a, **k)
            return answers[len(self.calls) - 1]

    pear = client(Limited(None))
    assert pear.ratings().loc[0, "team"] == "LSU" and slept == [18] and len(pear.session.calls) == 2


def test_rate_limit_raises_without_wait_and_for_the_monthly_limit(monkeypatch):
    monkeypatch.setattr("pearatings.client.time.sleep", lambda s: pytest.fail("slept"))
    minute = FakeResponse(429, {"detail": "Rate limit: 60 requests per minute"}, headers={"Retry-After": "17"})
    with pytest.raises(RateLimitError) as e:
        client(minute, wait=False).ratings()
    assert e.value.retry_after == 17
    month = FakeResponse(429, {"detail": "Monthly limit reached"}, headers={"Retry-After": "864000"})
    with pytest.raises(RateLimitError) as e:
        client(month).ratings()
    assert e.value.retry_after == 864000


def test_account_and_portal(monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda url: pytest.fail("opened a browser"))
    pear = client(FakeResponse(body={"url": "https://billing.stripe.com/p/session/x"}))
    assert pear.billing_portal() == "https://billing.stripe.com/p/session/x"
    assert pear.session.calls[0]["method"] == "POST" and pear.session.calls[0]["url"].endswith("/v1/account/portal")


def test_ratings_on_a_date():
    import datetime as dt
    pear = client(FakeResponse(body={"teams": [{"Team": "LSU"}], "date": "April 18, 2027", "count": 1}))
    pear.ratings("2027-04-18")
    pear.ratings(dt.date(2027, 4, 18), sport="softball")
    assert [c["url"] for c in pear.session.calls] == ["http://api.test/v1/baseball/d1/ratings/2027-04-18",
                                                      "http://api.test/v1/softball/d1/ratings/2027-04-18"]


GAME = {"game_id": "S2-2026-00001", "date": "2026-03-01", "home": {"team": "A", "score": 3}, "away": {"team": "B"},
        "expected": {"home": {"xR": 4.1}},
        "teams": {"away": {"side": "away", "R": 1}, "home": {"side": "home", "R": 3}},
        "batting": {"away": [{"side": "away", "player": "x", "HR": 1}], "home": [{"side": "home", "player": "y"}]},
        "pitching": {"away": [{"side": "away"}], "home": []}, "plays": [{"seq": 1, "home_wp": 0.5}, {"seq": 2}]}


def test_box_score_game_is_a_nested_dict():
    pear = client(FakeResponse(body=GAME))
    box = pear.box_score("S2-2026-00001")
    assert pear.session.calls[0]["url"] == "http://api.test/v1/softball/d2/box-score/S2-2026-00001"
    assert box["game"]["home"] == {"team": "A", "score": 3} and box["game"]["expected"]["home"]["xr"] == 4.1
    assert len(box["batting"]) == 2 and "hr" in box["batting"].columns and len(box["teams"]) == 2
    assert set(box["batting"]["game_id"]) == {"S2-2026-00001"} and len(box["plays"]) == 2
    with pytest.raises(ValueError):
        pear.box_score("2026-00001")


def test_play_by_play_and_team_season():
    pear = client(FakeResponse(body={k: v for k, v in GAME.items() if k not in ("batting", "pitching", "teams")}))
    plays = pear.play_by_play("B1-2026-00001")
    assert list(plays["seq"]) == [1, 2] and plays.attrs["home"]["team"] == "A" and "home_win_prob" in plays.columns
    pear = client(FakeResponse(body={"team": "LSU", "season": 2026, "count": 2,
                                     "games": [GAME, dict(GAME, game_id="S2-2026-00002")]}))
    season = pear.team_games("LSU", 2026, sport="softball", division="d2")
    assert pear.session.calls[0]["url"] == "http://api.test/v1/softball/d2/team/LSU/games/2026"
    assert len(season["games"]) == 2 and len(season["plays"]) == 4 and season["games"].attrs["season"] == 2026
    assert {"home_team", "home_score", "away_team", "expected_home_xr"} <= set(season["games"].columns)
    plays = pear.team_play_by_play("LSU")
    assert pear.session.calls[-1]["url"] == "http://api.test/v1/baseball/d1/team/LSU/play-by-play"
    assert set(plays["game_id"]) == {"S2-2026-00001", "S2-2026-00002"} and len(plays.attrs["games"]) == 2


def test_box_score_lineups_roles_and_fielders():
    game = dict(GAME, pitching={"away": [{"side": "away", "player": "p", "role": "starter"}], "home": []},
                lineups={"away": {"pitcher": {"player_id": "P1", "player": "p"},
                                  "batters": [{"slot": 1, "player_id": "P2", "player": "b", "pos": "SS"}]},
                         "home": {"pitcher": None, "batters": []}},
                plays=[{"seq": 1, "fielders": [{"pos": "SS", "player_id": "P9", "player": "s"},
                                               {"pos": "1B", "player_id": "P8", "player": "f"}]}])
    box = client(FakeResponse(body=game)).box_score("B1-2026-00001")
    assert "lineups" not in box["game"] and box["pitching"]["role"].tolist() == ["starter"]
    assert box["lineups"].iloc[0].to_dict() == {"side": "away", "slot": 1, "player_id": "P2", "player": "b",
                                                "pos": "SS", "game_id": "S2-2026-00001"}
    touches = box["plays"].explode("fielders")
    assert [f["pos"] for f in touches["fielders"]] == ["SS", "1B"]


def test_team_pitching_usage_lineups_and_fielding():
    base = "baseball/d1/team/LSU/"
    pear = client(Routes({
        base + "pitching-usage/2026": {"team": "LSU", "season": 2026, "games": [{"game_id": "g1", "pitches": 140}],
                                       "pitchers": [{"player_id": "P1", "player": "a", "g": 2, "gs": 1, "outings": [
                                           {"game_id": "g1", "role": "starter", "pitches": 90},
                                           {"game_id": "g2", "role": "closer", "pitches": 15}]}]},
        base + "lineups": {"team": "LSU", "season": 2026, "pitchers": [{"player_id": "P1", "player": "a", "gs": 1}],
                           "games": [{"game_id": "g1", "date": "2026-02-13", "opponent": "X",
                                      "pitcher": {"player_id": "P1", "player": "a"},
                                      "batters": [{"slot": 1, "player_id": "P2", "player": "b", "pos": "SS"}]}],
                           "batters": [{"player_id": "P2", "player": "b", "gs": 1, "positions": {"SS": 1, "C": 0},
                                        "slots": {"1": 1}}]},
        base + "fielding": {"team": "LSU", "season": 2026, "count": 1,
                            "fielding": [{"player_id": "P2", "pos": "SS", "g": 1, "po": 2}]},
    }))
    usage = pear.team_pitching_usage("LSU", 2026)
    assert usage["outings"][["player_id", "role"]].values.tolist() == [["P1", "starter"], ["P1", "closer"]]
    assert "outings" not in usage["pitchers"].columns and usage["games"].attrs == {"team": "LSU", "season": 2026}
    starts = pear.team_lineups("LSU")
    assert starts["games"].iloc[0][["pitcher_id", "pitcher"]].tolist() == ["P1", "a"]
    assert starts["lineups"].iloc[0]["pos"] == "SS" and starts["lineups"].iloc[0]["opponent"] == "X"
    assert list(starts["batters"].columns) == ["player_id", "player", "gs", "pos_c", "pos_ss", "slot_1"]
    fielding = pear.team_fielding("LSU")
    assert fielding.iloc[0]["po"] == 2 and fielding.attrs["season"] == 2026


def test_tier_error_names_the_tier():
    resp = FakeResponse(status=403, body={"detail": "This endpoint needs the Pro tier or higher; this key is on Free."})
    resp.headers = {"X-Pear-Required-Tier": "pro"}
    with pytest.raises(TierError) as e:
        client(resp).lookup(2026)
    assert e.value.required_tier == "pro" and e.value.status_code == 403 and "Pro tier" in str(e.value)
    with pytest.raises(AuthenticationError):   # a lapsed or revoked key: no tier header
        client(FakeResponse(status=403, body={"detail": "not active"})).ratings()


def test_lookup_values_become_named_columns():
    games = {"total": 9, "columns": [{"key": "c0"}, {"key": "c1"}, {"key": "c2"}],
             "rows": [{"game_id": "B1-2026-1", "home": "NIU", "away": "LSU", "home_R": 8, "away_R": 21, "innings": 12,
                       "values": [{"home": 8, "away": 21}, 37, 12]}]}
    pear = client(FakeResponse(body=games))
    df = pear.lookup(2026, conditions=[{"kind": "team", "field": "R", "op": ">=", "value": 20, "scope": "either"},
                                       {"kind": "team", "field": "H", "op": ">=", "value": 35, "scope": "total"},
                                       {"kind": "game", "field": "innings", "op": ">=", "value": 12}])
    assert df.iloc[0].to_dict() == {"game_id": "B1-2026-1", "home_team": "NIU", "away_team": "LSU", "home_score": 8,
                                    "away_score": 21, "innings": 12, "r_home": 8, "r_away": 21, "h_total": 37}
    assert df.attrs == {"total": 9} and pear.session.calls[0]["json"]["season_to"] == 2026
    players = {"total": 1, "sort": "HR", "columns": [], "rows": [{"player": "x", "home": False,
                                                                 "stats": {"PA": 6, "HR": 4, "2B": 0}}]}
    df = client(FakeResponse(body=players)).lookup(2021, 2026, mode="players")
    assert df.iloc[0].to_dict() == {"player": "x", "home": False, "pa": 6, "hr": 4, "2b": 0}


VIEW = {"date": "January 01, 2027", "conferences": [{"teams": [
    {"team": "LSU", "conference": "SEC", "pcr": 5, "tsr": 6.17, "record": {"wins": 0, "losses": 0},
     "conf_record": {"wins": 0, "losses": 0}, "projected_record": {"wins": 42, "losses": 12},
     "projected_conf_record": {"wins": 19, "losses": 11}}]}]}
SIMULATION = {"generated_date": "2026-12-01", "projected_pcr": {"simulations": 1000, "bubble_pcr": 45, "teams": [
    {"team": "LSU", "projected_pcr": 4, "pcr_score": 0.9, "conference": "SEC", "rating": 6.05, "field_pct": 94.3,
     "record": {"wins": 42, "losses": 12}, "avg_record": {"wins": 38.7, "losses": 15.3}, "seed": 1}]},
    "tournament_outlook": {"last_four_in": ["Duke"], "regionals": []}}


def test_projections_joins_the_simulation_on_the_pro_tier():
    pear = client(Routes({"baseball/d1/conference-view": VIEW, "baseball/d1/season-projection": SIMULATION}))
    df = pear.projections()
    assert df.iloc[0].to_dict() == {
        "team": "LSU", "conference": "SEC", "pcr": 5, "rating": 6.17, "wins": 0, "losses": 0, "conf_wins": 0,
        "conf_losses": 0, "projected_wins": 42, "projected_losses": 12, "projected_conf_wins": 19,
        "projected_conf_losses": 11, "projected_pcr": 4, "projected_pcr_score": 0.9, "projected_rating": 6.05,
        "field_prob": 0.943, "seed": 1, "avg_wins": 38.7, "avg_losses": 15.3}
    assert df.attrs == {"date": "2027-01-01", "generated_date": "2026-12-01", "simulations": 1000, "bubble_pcr": 45,
                        "last_four_in": ["Duke"]}


def test_projections_below_pro_is_the_free_table_and_asks_once():
    refused = FakeResponse(403, {"detail": "needs Pro"}, headers={"X-Pear-Required-Tier": "pro"})
    pear = client(Routes({"baseball/d1/conference-view": VIEW, "baseball/d1/season-projection": refused}))
    df = pear.projections()
    assert "projected_wins" in df.columns and "projected_pcr" not in df.columns and df.attrs == {"date": "2027-01-01"}
    pear.projections()
    assert pear.session.paths().count("baseball/d1/season-projection") == 1


COACHES = {
    "baseball/d1/coaches": {"count": 3, "coaches": [
        {"coach_id": "C1", "name": "Jay Johnson", "first_season": 2014, "teams": ["LSU", "Arizona"]},
        {"coach_id": "C2", "name": "An Assistant", "first_season": 2020, "teams": ["LSU"]},
        {"coach_id": "C3", "name": "Other", "first_season": 2014, "teams": ["Texas"]}]},
    "baseball/d1/coach-tenures": {"tenures": [
        {"coach_id": "C1", "coach": "Jay Johnson", "team": "Arizona", "first_season": 2016, "last_season": 2021,
         "seasons": 6, "wins": 208, "losses": 114, "best_tsr_rank": 9, "current": False},
        {"coach_id": "C1", "coach": "Jay Johnson", "team": "LSU", "first_season": 2022, "last_season": 2027,
         "seasons": 5, "wins": 222, "losses": 97, "best_tsr_rank": 1, "current": True},
        {"coach_id": "C3", "coach": "Other", "team": "Texas", "first_season": 2010, "first_season_known": False,
         "last_season": 2016, "seasons": 3, "wins": None, "losses": None, "best_tsr_rank": None, "current": False}]},
    "baseball/d1/teams": {"teams": ["LSU", "Arizona", "Texas"]},
}


def test_coaches_is_one_row_per_coach_with_the_head_coaching_record():
    pear = client(Routes(COACHES))
    df = pear.coaches()
    assert list(df.columns) == ["coach_id", "coach", "first_season", "teams", "head_seasons", "head_wins",
                                "head_losses", "best_rating_rank", "head_team", "tenures"]
    jay, assistant, other = df.to_dict("records")
    assert (jay["head_seasons"], jay["head_wins"], jay["head_losses"], jay["best_rating_rank"], jay["head_team"]) == (
        11, 430, 211, 1, "LSU")
    assert [t["team"] for t in jay["tenures"]] == ["Arizona", "LSU"] and jay["tenures"][1]["best_rating_rank"] == 1
    assert "coach_id" not in jay["tenures"][0] and "coach" not in jay["tenures"][0]
    assert (assistant["head_seasons"], assistant["head_wins"], assistant["tenures"]) == (0, 0, [])
    assert pd.isna(assistant["head_team"]) and pd.isna(other["head_team"])
    assert other["head_wins"] == 0 and pd.isna(other["best_rating_rank"])
    assert df.attrs == {"count": 3} and pear.session.paths() == ["baseball/d1/coaches", "baseball/d1/coach-tenures"]
    lsu = pear.coaches(team="lsu")
    assert lsu["coach"].tolist() == ["Jay Johnson", "An Assistant"] and lsu.attrs == {"count": 3}
    with pytest.raises(NotFoundError, match="No team named"):
        pear.coaches(team="Louisiana State")


def test_staffs_and_head_coaches():
    def staffs(call):
        rows = [{"team": "LSU", "coach_id": "C1", "name": "Jay Johnson", "title": "Head Coach", "role": "head"}]
        return {"season": 2026, "staffs": rows if call["params"].get("team") in (None, "LSU") else []}

    pear = client(Routes({
        "baseball/d1/staffs": staffs, "baseball/d1/teams": {"teams": ["LSU"]},
        "baseball/d1/head-coaches": {"head_coaches": [{"season": 2026, "team": "LSU", "coach": "Jay Johnson",
                                                       "W": 30, "L": 28, "tsr_rank": 18}]}}))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        staff = pear.staffs(2026, team="lsu")
        head = pear.head_coaches(2026)
    assert staff.iloc[0].to_dict() == {"season": 2026, "team": "LSU", "coach_id": "C1", "coach": "Jay Johnson",
                                       "title": "Head Coach", "role": "head"}
    assert [c["params"].get("team") for c in pear.session.calls[:3]] == ["lsu", None, "LSU"]
    assert head.iloc[0].to_dict() == {"season": 2026, "team": "LSU", "coach": "Jay Johnson", "wins": 30,
                                      "losses": 28, "rating_rank": 18}
    assert pear.session.calls[-1]["params"] == {"season": 2026}


def test_history_is_one_team_or_every_team():
    pear = client(Routes({"baseball/d2/history": {"team": "Tampa", "history": [{"season": 2026, "rating": 3.1}]},
                          "baseball/d1/historical-table": {"data": [{"team": "LSU", "season": 2026, "tsr": 6.2}]}}))
    one = pear.history("Tampa", division="d2")
    assert one.attrs == {"team": "Tampa"} and pear.session.calls[0]["params"] == {"team": "Tampa"}
    assert pear.history().iloc[0].to_dict() == {"team": "LSU", "season": 2026, "rating": 6.2}


def test_parks_totals_and_daily_ratings_urls():
    import datetime as dt
    pear = client(FakeResponse(body={"teams": [{"Team": "LSU", "power_rating": 6.0}], "parks": [{"venue": "LSU"}],
                                     "days": [], "date": "2024-04-15", "season": 2024}))
    parks = pear.park_factors(2025, sport="softball", division="d2")
    pear.schedule(2026, division="d3")
    pear.season_totals(2025, sport="softball")
    df = pear.daily_ratings(dt.date(2024, 4, 15))
    pear.team_daily_ratings("Texas A&M", 2024)
    calls = [(c["url"].removeprefix("http://api.test/v1/"), c["params"]) for c in pear.session.calls]
    assert calls == [("softball/d2/park-factors", {"season": 2025}), ("baseball/d3/schedule", {"season": 2026}),
                     ("softball/d1/team-stats", {"season": 2025}), ("baseball/d1/daily-ratings/2024-04-15", {}),
                     ("baseball/d1/team/Texas%20A%26M/daily-ratings", {"season": 2024})]
    assert list(parks.columns) == ["team"] and df.loc[0, "rating"] == 6.0 and df.attrs["date"] == "2024-04-15"


def test_more_endpoints_urls():
    pear = client(FakeResponse(body={"teams": [], "conferences": [], "games": [], "players": [{"name": "x"}],
                                     "matrix": []}))
    pear.team_info(sport="softball", division="d3")
    pear.conference_ratings(2025)
    found = pear.player_search("dawson park", sport="softball")
    pear.returning()
    pear.portal()
    pear.run_expectancy(2026, division="d2")
    calls = [(c["url"].removeprefix("http://api.test/v1/"), c["params"]) for c in pear.session.calls]
    assert calls == [("softball/d3/team-info", {}), ("baseball/d1/conference-ratings", {"season": 2025}),
                     ("softball/players/search", {"q": "dawson park"}), ("baseball/d1/returning", {}),
                     ("baseball/d1/portal", {}), ("baseball/d2/run-expectancy", {"season": 2026})]
    assert list(found.columns) == ["player"]


def test_routes_added_in_1_4():
    import datetime as dt
    body = {"teams": [{"team": "LSU", "W": 3, "L": 1, "T": 0, "xR": 9.1}], "players": [{"team": "LSU", "p_SO": 9}],
            "games": [{"game_id": "g", "changes": ["final"]}], "days": [], "as_of": "2027-03-02T00:00:00Z"}
    pear = client(FakeResponse(body=body))
    assert pear.changes(dt.date(2027, 3, 1)).attrs["as_of"] == "2027-03-02T00:00:00Z"
    pear.pregame(2026, sport="softball")
    teams = pear.team_splits(2026, start=dt.date(2026, 4, 1), conference_games=False, opponent_rank=50)
    pear.player_splits(2026, side="pitching", site="home", team="LSU", division="d2")
    pear.times_through_order(2026, team="LSU")
    pear.returning(sport="softball", division="d3")
    pear.daily_ratings("2025-04-10", division="d2")
    pear.team_daily_ratings("LSU", 2025, sport="softball")
    calls = [(c["url"].removeprefix("http://api.test/v1/"), c["params"]) for c in pear.session.calls]
    assert calls == [
        ("baseball/d1/changes", {"since": "2027-03-01"}), ("softball/d1/pregame", {"season": 2026}),
        ("baseball/d1/splits/teams", {"season": 2026, "start": "2026-04-01", "conference_games": "false", "opponent_rank": 50}),
        ("baseball/d2/splits/players", {"season": 2026, "site": "home", "team": "LSU", "side": "pitching"}),
        ("baseball/d1/times-through-order", {"season": 2026, "team": "LSU"}), ("softball/d3/returning", {}),
        ("baseball/d2/daily-ratings/2025-04-10", {}), ("softball/d1/team/LSU/daily-ratings", {"season": 2025})]
    assert list(teams.columns) == ["team", "wins", "losses", "ties", "xr"]
    with pytest.raises(ValueError):
        pear.player_splits(2026, side="bat")


def test_combined_ratings_by_season_and_sport():
    pear = client(FakeResponse(body=[{"Team": "LSU", "Calibrated_Rating": 7.1, "Division": "D1"}]))
    assert list(pear.combined_ratings().columns) == ["team", "calibrated_rating", "division"]
    both = pear.combined_ratings([2024, 2025], sport="softball")
    calls = [(c["url"].removeprefix("http://api.test/v1/"), c["params"]) for c in pear.session.calls]
    assert calls == [("baseball/combined-ratings", {}), ("softball/combined-ratings", {"season": 2024}),
                     ("softball/combined-ratings", {"season": 2025})]
    assert both["season"].tolist() == [2024, 2025]
    with pytest.raises(ValueError):
        pear.combined_ratings(sport="football")


def test_schedule_has_the_same_flat_columns_every_season():
    linked = {"Tampa": {"division": "d2", "team": "Tampa"}}
    rows = [{"game_id": "a", "home_team": "LSU", "away_team": "Tulane", "time": "6:00 PM CT", "other_divisions": None},
            {"game_id": "b", "home_team": "Tampa", "away_team": "Florida", "time": None, "other_divisions": linked}]
    df = client(FakeResponse(body={"season": 2026, "games": rows})).schedule(2026)
    old = client(FakeResponse(body={"season": 2022, "games": [{"game_id": "c", "home_team": "LSU"}]})).schedule(2022)
    assert tuple(df.columns) == tuple(old.columns) == _SCHEDULE_COLUMNS
    assert df["home_other_division"].fillna("").tolist() == ["", "d2"] and df["home_other_team"].fillna("").tolist() == ["", "Tampa"]
    assert df["away_other_team"].isna().all() and df["home_team"].tolist() == ["LSU", "Tampa"]


def test_box_game_rows_have_the_same_flat_columns():
    side = {"team": "LSU", "score": 3, "other_division": None}
    bare = {"game_id": "a", "home": side, "away": side, "where": None, "expected": None, "excitement": None, "decisions": None}
    full = {"game_id": "b", "home": dict(side, other_division={"division": "d3", "team": "X"}), "away": side,
            "where": {"venue": "Box"}, "expected": {"home": {"xR": 2.0}}, "excitement": {"value": 1.0},
            "decisions": {"plays": [{"seq": 5, "kind": "STEAL"}], "total": {"home": 0.1, "away": 0.0}}}
    one, two = (_box_tables(g, _FULL_GAME_COLUMNS)["games"] for g in ([bare], [bare, full]))
    assert tuple(one.columns) == tuple(two.columns) == _FULL_GAME_COLUMNS
    assert two["home_other_division"].fillna("").tolist() == ["", "d3"] and two["expected_home_xr"].tolist()[1] == 2.0
    calls = _box_tables([full])["decisions"]
    assert list(calls.columns) == list(_DECISION_COLUMNS) and calls.loc[0, ["seq", "kind", "game_id"]].tolist() == [5, "STEAL", "b"]


@pytest.mark.parametrize("game_id,where", [("B1-2026-00001", "baseball/d1"), ("B3-2026-00001", "baseball/d3"),
                                           ("B4-2026-00001", "baseball/naia"), ("B5-2026-00001", "baseball/juco"),
                                           ("S3-2026-00001", "softball/d3")])
def test_a_game_id_names_its_division(game_id, where):
    pear = client(FakeResponse(body=dict(GAME, game_id=game_id)))
    pear.box_score(game_id)
    assert pear.session.calls[0]["url"] == f"http://api.test/v1/{where}/box-score/{game_id}"


def test_a_game_id_of_no_division_fails_before_any_request():
    pear = client(FakeResponse(body=GAME))
    for game_id in ("B0-2026-00001", "B6-2026-00001", "S4-2026-00001"):
        with pytest.raises(ValueError):
            pear.box_score(game_id)
    assert pear.session.calls == []


def test_games_of_a_team_s_season_corrects_the_name():
    def games(call):
        rows = [{"home_team": "LSU", "away_team": "Rice"}] if call["params"]["team"] == "LSU" else []
        return {"games": rows}
    routes = Routes({"baseball/d1/games": games, "baseball/d1/teams": {"teams": ["LSU", "Rice"]}})
    assert len(client(routes).games(team="lsu", season=2026)) == 1
    assert routes.paths() == ["baseball/d1/games", "baseball/d1/teams", "baseball/d1/games"]


def test_preview_is_nested_with_tables():
    side = {"team": "LSU", "ratings": {"power_rating": 6.1, "PCR": 2}, "form": None,
            "recent_starts": [{"player": "A", "outs": 18}]}
    routes = Routes({"baseball/d1/preview/B1-2027-00001": {"game_id": "B1-2027-00001", "media": [], "home": side, "away": side,
                                                         "projection": {"home_win_prob": 0.6, "margin": 1.2, "total": 11.0}}})
    out = client(routes).preview("B1-2027-00001")
    assert out["home"]["ratings"] == {"rating": 6.1, "pcr": 2} and out["projection"]["margin"] == 1.2
    assert out["away"]["recent_starts"].loc[0, "outs"] == 18 and out["media"].empty


REMOVED = {"team_stats", "team", "team_conferences", "conferences", "conference_standings", "records", "pcr_ranks",
           "twitter", "cities", "coach_tenures", "conference_projections",
           "season_projection", "historical_table", "lookup_options", "tournament_regionals", "tournament_team",
           "simulate_bracket", "d2_simulate_cary", "naia_simulate_regional", "naia_simulate_ws", "naia_ws_odds"}


def test_methods_removed_in_1_3_say_what_to_use_instead():
    from pearatings.client import _REMOVED
    assert set(_REMOVED) == REMOVED and not REMOVED & set(dir(Pear))
    pear = client(FakeResponse(body={"teams": [{"Team": "LSU", "twitter": "x"}]}))
    with pytest.raises(AttributeError, match=r"pear\.twitter\(\) was removed in pearatings 1\.3\.0\. Use the twitter "
                                             r"column of team_info\(\)"):
        pear.twitter()
    with pytest.raises(AttributeError, match="season_totals"):
        pear.team_stats(2025)
    with pytest.raises(AttributeError, match="'Pear' object has no attribute 'nothing'"):
        pear.nothing
    assert not hasattr(pear, "simulate_bracket") and pear.session.calls == []
    assert pear.team_info().loc[0, "twitter"] == "x"


def test_methods_that_stay_do_not_warn():
    pear = client(FakeResponse(body={"teams": [{"Team": "LSU"}], "games": [], "stats": []}))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        pear.ratings()
        pear.stats(2026)
        pear.season_totals(2026)
        pear.games("2026-04-18")
        pear.schedule(2026)
        pear.teams()


def test_a_call_that_never_reached_the_api_is_sent_again(monkeypatch):
    import requests
    slept = []
    monkeypatch.setattr("pearatings.client.time.sleep", slept.append)
    gateway = FakeResponse(502, None)
    gateway.text = "<html>Bad Gateway</html>"
    answers = [requests.ConnectionError("refused"), gateway, FakeResponse(body={"teams": [{"Team": "LSU"}]})]

    class Flaky(FakeSession):
        def request(self, *a, **k):
            super().request(*a, **k)
            answer = answers[len(self.calls) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer

    pear = client(Flaky(None))
    assert pear.ratings().loc[0, "team"] == "LSU" and slept == [1.0, 3.0] and len(pear.session.calls) == 3

    answers[:] = [requests.ConnectionError("refused")] * 3
    with pytest.raises(PearError, match="Could not reach"):
        client(Flaky(None)).ratings()
    answers[:] = [requests.ReadTimeout("slow")]
    with pytest.raises(PearError):
        client(Flaky(None)).ratings()
    with pytest.raises(PearError):
        client(Flaky(None), retries=0).ratings()


def test_the_api_s_own_errors_are_not_retried(monkeypatch):
    monkeypatch.setattr("pearatings.client.time.sleep", lambda s: pytest.fail("slept"))
    pear = client(FakeResponse(503, {"detail": "No games yet this season"}))
    with pytest.raises(APIError, match="No games yet"):
        pear.ratings()
    assert len(pear.session.calls) == 1


def test_usage_comes_from_the_response_headers():
    pear = client(FakeResponse(body={"teams": []}, headers={
        "X-RateLimit-Limit-Month": "25000", "X-RateLimit-Remaining-Month": "24990",
        "X-RateLimit-Limit-Minute": "120", "X-RateLimit-Remaining-Minute": "119"}))
    assert pear.calls_left is None and pear.usage == {}
    pear.ratings()
    assert pear.calls_left == 24990
    assert pear.usage == {"minute_limit": 120, "minute_left": 119, "month_limit": 25000, "month_left": 24990}
    pear.session.response = FakeResponse(body={"teams": []})
    pear.ratings()
    assert pear.calls_left == 24990


def test_a_list_of_seasons_is_one_call_a_season():
    def stats(call):
        season = call["params"]["season"]
        return {"season": season, "stats": [{"Team": "LSU", "Rating": season - 2020}], "date": "x"}

    def box(season):
        return {"team": "LSU", "season": season, "count": 1, "games": [dict(GAME, game_id=f"S2-{season}-00001")]}

    routes = Routes({"baseball/d1/stats": stats, "baseball/d1/teams": {"teams": ["LSU"]},
                     "baseball/d1/team/LSU/box-scores/2025": box(2025), "baseball/d1/team/LSU/box-scores/2026": box(2026)})
    pear = client(routes)
    df = pear.stats(range(2024, 2027))
    assert list(df["season"]) == [2024, 2025, 2026] and list(df["rating"]) == [4, 5, 6]
    assert df.attrs == {"date": "x", "seasons": [2024, 2025, 2026]} and len(routes.calls) == 3
    assert pear.stats(2026).attrs["season"] == 2026 and "season" not in pear.stats(2026).columns

    tables = pear.team_box_scores("LSU", [2025, 2026])
    assert list(tables["games"]["season"]) == [2025, 2026] and tables["games"].attrs["seasons"] == [2025, 2026]
    assert list(tables["batting"]["game_id"]) == ["S2-2025-00001"] * 2 + ["S2-2026-00001"] * 2
    with pytest.raises(ValueError):
        pear.stats([])
    assert "`season` also takes a list" in Pear.stats.__doc__ and "`season` also takes" not in Pear.ratings.__doc__


def test_a_season_file_is_read_as_the_game_tables_are():
    plays = (b'game_id,date,seq,text,home_wp,hitter_id,balls,fielders\n'
             b'B1-2026-00001,2026-02-13,1,"Smith grounded out to ss (1-0 B).",0.48,P00000001,1,'
             b'"[{""pos"":""SS"",""player_id"":""P00000002"",""player"":""Jo Lee""}]"\n'
             b'B1-2026-00001,2026-02-13,2,"Lee to p for Day.",0.48,,,[]\n')
    pitching = b"game_id,date,side,player_id,player,IP,role\nB1-2026-00001,2026-02-13,home,P00000003,A B,6.0,starter\n"
    routes = Routes({"baseball/d1/season/2026/plays": FakeResponse(content=plays),
                     "baseball/d1/season/2026/pitching": FakeResponse(content=pitching)})
    pear = client(routes)
    df = pear.season_play_by_play(2026)
    assert list(df.columns) == ["game_id", "date", "seq", "text", "home_win_prob", "hitter_id", "balls", "fielders"]
    assert df.loc[0, "fielders"] == [{"pos": "SS", "player_id": "P00000002", "player": "Jo Lee"}]
    assert df.loc[1, "fielders"] == [] and df.attrs == {"season": 2026}
    tables = pear.season_box_scores(2026, tables="pitching")
    assert list(tables) == ["pitching"] and tables["pitching"].loc[0, "role"] == "starter"
    assert tables["pitching"].loc[0, "player_id"] == "P00000003" and len(routes.calls) == 2
    with pytest.raises(ValueError, match="season_play_by_play"):
        pear.season_box_scores(2026, tables=["plays"])


def test_find_game_is_not_another_teams_with_a_longer_name():
    rows = [{"home_team": "Union (KY)", "away_team": "Bryan", "game_id": "B4-2026-00001"},
            {"home_team": "Reinhardt", "away_team": "Union", "game_id": "B4-2026-00002"}]
    pear = client(FakeResponse(body={"games": rows, "date": "2026-04-18"}))
    assert pear.find_game("union", "2026-04-18", division="naia") == "B4-2026-00002"


def test_find_game_and_find_player():
    day = {"date": "2026-04-18", "count": 2, "games": [
        {"home_team": "LSU", "away_team": "Florida", "game_id": "B1-2026-05001", "Location": "Home"},
        {"home_team": "LSU", "away_team": "Florida", "game_id": "B1-2026-05002", "Location": "Home"}]}
    one = {"date": "2026-04-19", "count": 1, "games": [day["games"][0]]}
    players = [{"player_id": "P00000001", "name": "Dawson Park", "last_team": "LSU", "last_season": 2026},
               {"player_id": "P00000002", "name": "Dawson Parker", "last_team": "Rice", "last_season": 2024}]
    roster = {"team": "LSU", "season": 2026, "players": [{"player_id": "P00000009", "player": "Jake Brown"},
                                                         {"player_id": "P00000001", "player": "Dawson Park"}]}

    def games(call):
        return {"2026-04-18": day, "2026-04-19": one}.get(call["params"]["date"], {"date": "2026-04-21", "games": []})

    routes = Routes({"baseball/d1/games": games, "baseball/d1/teams": {"teams": ["LSU"]},
                     "baseball/players/search": lambda call: {"players": [p for p in players if call["params"]["q"].lower() in p["name"].lower()], "total": 2},
                     "baseball/d1/roster": roster})
    pear = client(routes)
    assert pear.find_game("LSU", "2026-04-19") == "B1-2026-05001"
    assert routes.calls[-1]["params"] == {"date": "2026-04-19", "team": "LSU", "season": 2026}
    assert pear.find_game("LSU", "2026-04-18", game=2) == "B1-2026-05002"
    with pytest.raises(ValueError, match="B1-2026-05001, B1-2026-05002"):
        pear.find_game("LSU", "2026-04-18")
    with pytest.raises(NotFoundError, match="No game"):
        pear.find_game("LSU", "2026-04-20")

    assert pear.find_player("dawson park") == "P00000001"
    with pytest.raises(ValueError, match="2 players match"):
        pear.find_player("dawson")
    assert pear.find_player("brown", team="LSU", season=2026) == "P00000009"
    with pytest.raises(NotFoundError):
        pear.find_player("nobody", team="LSU", season=2026)


def test_columns_says_what_a_column_means():
    pear = client(FakeResponse(body={"teams": [{"Team": "LSU", "Rating": 5.1, "adjo_rank": 3, "made_up": 1}]}))
    described = pear.columns(pear.ratings())
    assert list(described["column"]) == ["team", "rating", "adjo_rank", "made_up"] and len(pear.session.calls) == 1
    assert "Team Strength Rating" in described.loc[1, "meaning"] and described.loc[3, "meaning"] == ""
    assert described.loc[2, "meaning"].startswith("Rank in the division (1 is best) of `adjo`")
    assert {"pli", "p_gmli"} <= set(Pear.columns("leverage")["column"])
    assert Pear.columns("d_obp").loc[0, "meaning"].startswith("Allowed by the team's pitching and defense")
    assert len(Pear.columns()) > 300 and (Pear.columns()["meaning"].str.len() > 3).all()


def test_other_sports_take_their_own_paths_and_keep_their_columns():
    """Football, basketball and volleyball: the sport is spelled as the API's paths are, ratings take a season (and
    football a week), win chances stay 0 to 1 and the tables keep the API's columns."""
    game = {"game_id": "M2700001", "date": "2026-11-01", "home_team": "Villanova", "away_team": "Notre Dame",
            "home_win_prob": 0.5, "pregame_win_prob": 0.7332, "pregame_margin": 6.72, "margin": 0.13}
    routes = Routes({
        "football/fbs/ratings": {"season": 2026, "week": 5, "teams": [{"Team": "Georgia", "power_rating": 33.1,
                                                                    "conference_wins": 8, "PCR": 1}], "count": 1},
        "mens-basketball/d1/ratings": {"season": 2027, "date": "2026-12-30", "count": 1, "teams": [
            {"Team": "Duke", "power_rating": 36.8, "TSR_Rank": 1, "Pre_TSR": 36.9, "raw_TSR": 40.1, "GC_Plus": 30.0,
             "Proj_Wins": 28.1}]},
        "mens-basketball/d1/schedule": {"season": 2027, "count": 1, "games": [game]},
        "mens-basketball/d1/games": {"season": 2027, "date": "2026-11-01", "count": 1, "games": [game]},
        "womens-volleyball/d1/matchup": {"home_win_prob": 0.9316, "away_win_prob": 0.0684, "margin": 4.94},
        "womens-volleyball/d1/conference-logo/Big%20Ten": FakeResponse(content=b"png"),
        "conference-logo/SEC": FakeResponse(content=b"sec"),
        "football/fcs/preseason": FakeResponse(404, {"detail": "FCS football has no preseason ratings"}),
        "football/fbs/preseason": {"season": 2026, "count": 1, "teams": [{"Team": "Ohio State", "rank": 1,
                                                                        "power_rating": 29.57}]},
    })
    pear = client(routes)
    football = pear.ratings(sport="football", division="fbs", week=5)
    assert list(football.columns) == ["team", "rating", "conf_wins", "pcr"] and football.attrs["week"] == 5
    assert routes.calls[-1]["params"] == {"week": 5}
    hoops = pear.ratings(sport="mens_basketball", season=2027)
    assert list(hoops.columns) == ["team", "rating", "rating_rank", "preseason_rating", "rtsr", "control_plus",
                                   "projected_wins"]
    assert list(pear.schedule(sport="Mens Basketball").columns) == list(game)
    assert list(pear.games("2026-11-01", sport="mens-basketball").columns) == list(game)
    assert "season" not in routes.calls[-1]["params"]
    assert pear.matchup("Texas", "Nebraska", sport="womens-volleyball")["home_win_prob"] == 0.9316
    assert pear.conference_logo("Big Ten", sport="womens-volleyball") == b"png" and pear.conference_logo("SEC") == b"sec"
    assert list(pear.preseason(2026, sport="football", division="fbs").columns) == ["team", "rank", "rating"]
    with pytest.raises(NotFoundError):
        pear.preseason(2026, sport="football", division="fcs")
    for bad in (lambda: pear.ratings("2026-11-01", sport="football", division="fbs"), lambda: pear.ratings(season=2026),
                lambda: pear.ratings(sport="mens-basketball", week=3), lambda: pear.games(week=3),
                lambda: pear.ratings(sport="football", division="d1"),
                lambda: pear.stats(2026, sport="football", division="fbs")):
        with pytest.raises(ValueError):
            bad()
