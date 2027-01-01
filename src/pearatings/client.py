"""The `Pear` client: one method per kind of PEARatings data. Baseball and softball in full; football, men's and
women's basketball and women's volleyball with their ratings and schedule numbers (OTHER_SPORTS).

Return values follow two rules:
- One table comes back as a pandas DataFrame. Everything else in the response (the data date, season, totals, ...)
  is in `df.attrs`.
- Anything else comes back as a dict, in which every list of records is a DataFrame.

Names follow one rule too (since 1.2.0): every column is lowercase with underscores, and the same thing has the
same name in every table. `team`, `conference`, `season`, `date`, `rating` (the Team Strength Rating), `pcr`,
`gqi`, `line` (PEAR's line as text, "LSU -1.20"), `spread` (the line as a number), `home_win_prob` (0 to 1).
"""
import datetime as _dt
import difflib
import functools
import inspect
import io
import json as _json
import os
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Union
from urllib.parse import quote

import pandas as pd
import requests

from . import __version__
from .columns import describe as _describe
from .errors import (APIError, AuthenticationError, InvalidRequestError, NotFoundError, PearError,
                     RateLimitError, TierError)

DEFAULT_BASE_URL = "https://api.pearatings.com"
OTHER_SPORTS = ("football", "mens-basketball", "womens-basketball", "womens-volleyball")
DIVISIONS = {"baseball": ("d1", "d2", "d3", "naia", "juco"), "softball": ("d1", "d2", "d3"),
             "football": ("fbs", "fcs"), **{sport: ("d1", "d2", "d3") for sport in OTHER_SPORTS[1:]}}
_ERRORS = {400: InvalidRequestError, 401: AuthenticationError, 403: AuthenticationError, 404: NotFoundError,
           422: InvalidRequestError, 429: RateLimitError}
_PAGE = 200  # the API's largest page for the player leaderboard and Lookup
_MAX_WAIT = 60  # the longest the client sleeps on a rate limit: the per-minute limit resets within a minute
_GATEWAY = (502, 503, 504)  # what the server in front of the API answers while the API restarts
_BACKOFF = 1.0  # seconds before the first retry of a failed call; each later one waits three times longer
_USAGE = {"X-RateLimit-Limit-Minute": "minute_limit", "X-RateLimit-Remaining-Minute": "minute_left",
          "X-RateLimit-Limit-Month": "month_limit", "X-RateLimit-Remaining-Month": "month_left"}
_SEASON_TABLES = ("batting", "pitching", "teams", "lineups")

Date = Union[str, _dt.date]

# One name per thing. Applied to every column after it is lowercased.
_RENAME = {
    "power_rating": "rating", "tsr": "rating", "prr": "rating_rank", "tsr_rank": "rating_rank",
    "best_tsr_rank": "best_rating_rank", "avg_tsr": "avg_rating", "median_tsr": "median_rating",
    "best_team_tsr": "best_team_rating", "opponent_tsr": "opponent_rating_rank",
    "home_pr": "home_rating", "away_pr": "away_rating", "game_quality": "gqi",
    "pear": "line", "formatted_spread": "line", "is_conference_game": "conference_game",
    "home_wp": "home_win_prob", "year": "season", "team_name": "team", "data_date": "date",
    "pre_tsr": "preseason_rating", "pre_tsr_rank": "preseason_rating_rank", "pre_adjo": "preseason_adjo",
    "pre_adjd": "preseason_adjd", "pre_o": "preseason_offense", "pre_d": "preseason_defense",
    "raw_tsr": "rtsr", "raw_tsr_rank": "rtsr_rank", "raw_wab": "rwab", "raw_wab_rank": "rwab_rank",
    "gc": "game_control", "gc_rank": "game_control_rank", "gc_plus": "control_plus",
    "gc_plus_rank": "control_plus_rank", "gc_games": "game_control_games",
    "conference_wins": "conf_wins", "conference_losses": "conf_losses",
    "proj_wins": "projected_wins", "proj_losses": "projected_losses",
}
_PROJECTION = {
    "record_wins": "wins", "record_losses": "losses", "conf_record_wins": "conf_wins",
    "conf_record_losses": "conf_losses", "projected_record_wins": "projected_wins",
    "projected_record_losses": "projected_losses", "projected_conf_record_wins": "projected_conf_wins",
    "projected_conf_record_losses": "projected_conf_losses",
}
_SIMULATED = {
    "pcr_score": "projected_pcr_score", "rating": "projected_rating", "resume_quality": "projected_resume_quality",
    "sos": "projected_sos", "avg_record_wins": "avg_wins", "avg_record_losses": "avg_losses",
    "avg_conf_record_wins": "avg_conf_wins", "avg_conf_record_losses": "avg_conf_losses", "field_pct": "field_prob",
}
# players(sort=...) takes a column name in any case; the API wants its own spelling.
_PLAYER_SORT = {c.lower(): c for c in (
    "GP GS PA AB R H 2B 3B HR RBI BB HBP SO SB CS AVG OBP SLG OPS RE24 wRE24 PRV WPA pLI p_APP p_GS p_W p_L p_SV "
    "p_ip_outs p_H p_R p_ER p_BB p_SO p_HR p_ERA p_WHIP k9 bb9 p_BAA p_RE24 p_wRE24 p_PRV p_WPA p_pLI p_gmLI "
    "relief_apps p_SD p_MD p_NPGS p_NPmax p_110").split()}


def _name(col) -> str:
    """A column as the client names it: lowercase, underscores, one name per thing."""
    c = str(col)
    if c.startswith("stats."):
        c = c[6:]
    c = re.sub(r"[^0-9a-z]+", "_", c.lower()).strip("_")
    return _RENAME.get(c, c)


def _iso(value):
    """'June 23, 2026' and 'April 18th, 2026' as '2026-06-23' and '2026-04-18'; anything else unchanged."""
    if not isinstance(value, str):
        return value
    try:
        return _dt.datetime.strptime(re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", value), "%B %d, %Y").date().isoformat()
    except ValueError:
        return value[:10] if re.fullmatch(r"\d{4}-\d\d-\d\dT00:00:00", value) else value


def _tidy(df: pd.DataFrame, rename: Optional[dict] = None) -> pd.DataFrame:
    names, seen = [], set()
    for col in df.columns:
        new = _name(col)
        new = (rename or {}).get(new, new)
        if new in seen:   # two columns with one name: the later one keeps its full path
            new = re.sub(r"[^0-9a-z]+", "_", str(col).lower()).strip("_")
        seen.add(new)
        names.append(new)
    df.columns = names
    if "date" in df.columns:
        df["date"] = df["date"].map(_iso)
    return df


def _records(rows, rename: Optional[dict] = None) -> pd.DataFrame:
    """Rows as a DataFrame, a nested field one column per part."""
    return _tidy(pd.json_normalize([_flat_link(r) for r in rows]), rename) if rows else pd.DataFrame()


def _flat_link(row: dict) -> dict:
    """A game row with `other_divisions` ({team name: {division, team}}) as home_ / away_other_division and _other_team:
    flattened as it is, every such opponent's name would be two columns."""
    if "other_divisions" not in row:
        return row
    linked = row["other_divisions"] or {}
    out = {k: v for k, v in row.items() if k != "other_divisions"}
    for side in ("home", "away"):
        at = linked.get(row.get(f"{side}_team")) or {}
        out[f"{side}_other_division"], out[f"{side}_other_team"] = at.get("division"), at.get("team")
    return out


# Every column of the tables whose files differ by season or division (no game times before a season is played, no hits
# or ballpark in JUCO, ...): what a season does not have is an empty column, so seasons and divisions stack.
_LINK = ("home_other_division", "home_other_team", "away_other_division", "away_other_team")
_SCHEDULE_COLUMNS = (
    "game_id", "date", "time", "home_team", "away_team", "home_score", "away_score", "home_win_prob",
    "pregame_win_prob", "spread", "line", "gqi", "conference_game", "home_hits", "away_hits", "home_errors",
    "away_errors", "neutral", "venue_id", "venue", "city", "state", "media", *_LINK)
_GAMES_COLUMNS = (
    "home_team", "away_team", "neutral", "line", "gqi", "date", "time", "home_win_prob", "home_pcr", "away_pcr",
    "score", "home_conference", "away_conference", "conference_game", "home_wins", "home_losses", "away_wins",
    "away_losses", "home_conf_wins", "home_conf_losses", "away_conf_wins", "away_conf_losses", "home_hits",
    "away_hits", "home_errors", "away_errors", "home_innings", "away_innings", "game_id", "proj_home", "proj_away",
    "proj_total", "media", *_LINK)
_TEAM_SCHEDULE_COLUMNS = (
    "date", "opponent", "location", "home_team", "away_team", "home_score", "away_score", "result", "home_win_prob",
    "home_pcr", "away_pcr", "gqi", "line", "time", "conference_game", "game_id", "game_control", "home_innings",
    "away_innings", "home_hits", "away_hits", "home_errors", "away_errors", "proj_runs", "proj_opp_runs",
    "opponent_pcr", "team_win_prob", "opponent_rating_rank", "team_pcr", "media", "opponent_division",
    "opponent_team")
_TOTALS_COLUMNS = (
    "team", "conference", "g", "ab", "h", "ba", "2b", "3b", "hr", "tb", "slg", "obp", "hbp", "sf", "sh", "bb", "so",
    "rs", "ip", "ra", "er", "era", "whip", "kp9", "kp7", "wp9", "k_bb", "ha", "hb", "pbb", "po", "a", "e", "pct")
_BOX_GAME_COLUMNS = (
    "game_id", "season", "date", "neutral", "available", "event", "media", "source_url",
    *(f"{side}_{c}" for side in ("home", "away") for c in (
        "team", "score", "hits", "errors", "innings", "box_score_url", "other_division", "other_team")),
    "where_venue_id", "where_venue", "where_city", "where_state", "where_text",
    *(f"expected_{side}_{c}" for side in ("away", "home") for c in ("innings", "xr", "win_exp")),
    "pregame_home_win_prob", "pregame_line", "pregame_home_runs", "pregame_away_runs", "pregame_total",
    "pregame_before_game")
_FULL_GAME_COLUMNS = (
    *_BOX_GAME_COLUMNS, "win_prob_pregame", "excitement_value", "excitement_rank", "excitement_games",
    "decisions_total_away", "decisions_total_home")
_BATTING_COLUMNS = (
    "team", "opponent", "side", "player_id", "player", "first_name", "last_name", "jersey", "pos", "order", "spot",
    "starter", "ab", "r", "h", "2b", "3b", "hr", "rbi", "bb", "ibb", "so", "kl", "hbp", "sh", "sf", "sb", "cs", "gdp",
    "lob", "po", "a", "e", "game_id")


_DECISION_COLUMNS = ("seq", "kind", "side", "team", "player", "value", "through", "batters", "game_id")


def _fixed(df: pd.DataFrame, columns: Iterable[str]) -> pd.DataFrame:
    """The table with all of `columns`, in that order (an empty one for each it lacks), then any others it has."""
    columns, attrs = list(columns), df.attrs
    if not len(df):
        return df
    df = df.assign(**{c: None for c in columns if c not in df.columns})
    df = df[columns + [c for c in df.columns if c not in columns]]
    df.attrs = attrs
    return df


def _keys(obj):
    """A record (a dict of fields, not a dict keyed by team) with its keys named as columns are."""
    if isinstance(obj, dict):
        return {_name(k): _keys(v) for k, v in obj.items()}
    return obj


def _frames(obj):
    """Every list of records (dicts) inside a response becomes a DataFrame; dicts are walked recursively."""
    if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
        return _records(obj)
    if isinstance(obj, dict):
        return {k: _frames(v) for k, v in obj.items()}
    return obj


def _attrs(data: dict, *skip: str) -> dict:
    out = {}
    for k, v in data.items():
        if k not in skip:
            k = _name(k)
            out[k] = _iso(v) if k == "date" else v
    return out


def _table(data: dict, key: str, rename: Optional[dict] = None) -> pd.DataFrame:
    """data[key] as a DataFrame, with the rest of the response in .attrs."""
    df = _records(data.get(key), rename)
    df.attrs = _attrs(data, key)
    return df


def _season_tables(data: dict, **tables) -> Dict[str, pd.DataFrame]:
    """Each list of records as a DataFrame, its attrs the response's team and season."""
    out = {}
    for name, rows in tables.items():
        df = _records(rows)
        df.attrs = {"team": data.get("team"), "season": data.get("season")}
        out[name] = df
    return out


def _drop_none(d: Optional[dict]) -> Optional[dict]:
    return None if d is None else {k: v for k, v in d.items() if v is not None}


def _csv(values: Union[None, str, Iterable[str]]) -> Optional[str]:
    return values if values is None or isinstance(values, str) else ",".join(values)


def _sport(sport: str) -> str:
    """A sport as the API's paths spell it: "mens_basketball" and "Mens Basketball" are "mens-basketball"."""
    return re.sub(r"[\s_]+", "-", str(sport).strip().lower())


def _seg(text: str) -> str:
    """A team / conference / player name as one URL path segment."""
    return quote(str(text), safe="")


def _plain(name: str) -> str:
    """A team name without case, spaces or punctuation: 'Texas A&M' and 'texas a & m' are the same team."""
    return re.sub(r"[^a-z0-9]", "", str(name).casefold())


# Methods 1.3.0 removed, with what to use instead: calling one raises AttributeError with this text.
_NO_BRACKETS = "Bracket simulations are no longer in the client; the projected field is in tournament_outlook()."
_REMOVED = {
    "team_stats": "Use season_totals(): the same table under the name that says what it is.",
    "team": "Use ratings() or stats(season) with team_schedule(team): the same numbers and games.",
    "team_conferences": 'Use the conference column of ratings() or stats(season): '
                        'dict(zip(df["team"], df["conference"])).',
    "conferences": 'Use conference_ratings(season)["conference"], or the conference column of ratings().',
    "conference_standings": 'Use ratings() and keep one conference: df[df["conference"] == "SEC"].',
    "records": "Use stats() for wins, losses and pcr, or projections() for conference records.",
    "pcr_ranks": 'Use the pcr column of ratings(): dict(zip(df["team"], df["pcr"])).',
    "twitter": "Use the twitter column of team_info().",
    "cities": "Use the city and state columns of team_info().",
    "coach_tenures": "Use coaches(): each coach's row has the head coaching totals and a tenures list.",
    "conference_projections": "Use projections(): the same table plus, on the Pro tier, the season simulation.",
    "season_projection": "Use projections(): one row per team with the simulation's columns joined on.",
    "historical_table": "Use history() with no team.",
    "lookup_options": "Use lookup_fields(); the seasons and scopes are listed in help(pear.lookup).",
    "tournament_regionals": "The games are in schedule() and games(); the field is in tournament_outlook().",
    "tournament_team": "A team's numbers are in ratings() and stats(); the field is in tournament_outlook().",
    "simulate_bracket": _NO_BRACKETS,
    "d2_simulate_cary": _NO_BRACKETS,
    "naia_simulate_regional": _NO_BRACKETS,
    "naia_simulate_ws": _NO_BRACKETS,
    "naia_ws_odds": _NO_BRACKETS,
}


def _same(a, b) -> bool:
    try:
        return type(a) is type(b) and bool(a == b)
    except (TypeError, ValueError):
        return False


def _stack(parts: list):
    """[(season, result)] as one result: DataFrames stacked with a `season` column (dicts of them table by table),
    attrs the ones every season shares plus `seasons`."""
    first = parts[0][1]
    if isinstance(first, dict):
        names = list(dict.fromkeys(k for _, r in parts for k in r))
        return {k: _stack([(s, r[k]) for s, r in parts if k in r]) for k in names}
    if not isinstance(first, pd.DataFrame):
        return {s: r for s, r in parts}
    frames = []
    for season, df in parts:
        if "season" not in df.columns or df["season"].isna().all():
            df = df.drop(columns="season", errors="ignore")
            df.insert(0, "season", season)
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    attrs = {}
    for k, v in first.attrs.items():
        values = [df.attrs.get(k) for _, df in parts]
        if k == "season":
            continue
        if all(isinstance(x, list) for x in values):
            attrs[k] = [y for x in values for y in x]
        elif all(_same(x, v) for x in values):
            attrs[k] = v
    out.attrs = {**attrs, "seasons": [s for s, _ in parts]}
    return out


def _many_seasons(fn):
    """Lets a method's `season` be a list or range of seasons: one API call per season (as many as the method makes
    for one), the results stacked with a `season` column."""
    signature = inspect.signature(fn)

    @functools.wraps(fn)
    def inner(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        season = bound.arguments.get("season")
        if season is None or isinstance(season, (int, str)) or not isinstance(season, Iterable):
            return fn(*args, **kwargs)
        parts = []
        for one in season:
            bound.arguments["season"] = int(one)
            parts.append((int(one), fn(*bound.args, **bound.kwargs)))
        if not parts:
            raise ValueError("season is empty: pass a season or a list of seasons")
        return _stack(parts)
    inner.__doc__ = (fn.__doc__ or "") + ("\n\n        `season` also takes a list or range of seasons: one API call per "
                                          "season, stacked with a `season` column (attrs: seasons).")
    return inner


_GAME_SPORT = {"B": "baseball", "S": "softball"}   # a game id's number is the division's place in DIVISIONS
_GAME_PARTS = ("batting", "pitching", "teams", "plays", "lineups")
_GAME_BLOCKS = ("where", "expected", "pregame", "excitement", "decisions")   # a dict each, None on some games
_FIELD_ORDER = ("c", "1b", "2b", "3b", "ss", "lf", "cf", "rf", "dh", "p")


def _game_path(game_id: str) -> str:
    """A PEAR game id's sport/division: its prefix is the sport letter and the division number ("B1-2026-08361" =
    D1 baseball, "B4-..." = NAIA, "B5-..." = JUCO, "S2-..." = D2 softball)."""
    game_id = str(game_id)
    sport = _GAME_SPORT.get(game_id[:1])
    number = int(game_id[1]) if game_id[1:2].isdigit() else 0
    if sport is None or not 1 <= number <= len(DIVISIONS[sport]) or game_id[2:3] != "-":
        raise ValueError(f"Not a PEAR game id: {game_id!r} (looks like 'B1-2026-08361'; see games() / team_schedule())")
    return f"{sport}/{DIVISIONS[sport][number - 1]}"


def _game_row(g: dict) -> dict:
    """A game of the box score endpoints as its row of the `games` table: no player lines, an opponent from another
    division as two plain fields, and no empty block (it would be a column of its own)."""
    row = {k: v for k, v in g.items() if k not in _GAME_PARTS and not (k in _GAME_BLOCKS and v is None)}
    if row.get("decisions"):
        row["decisions"] = {k: v for k, v in row["decisions"].items() if k != "plays"}
    for side in ("home", "away"):
        if isinstance(row.get(side), dict):
            linked = row[side].get("other_division") or {}
            row[side] = {**row[side], "other_division": linked.get("division"), "other_team": linked.get("team")}
    return row


def _box_tables(games: List[dict], columns: Iterable[str] = _BOX_GAME_COLUMNS) -> Dict[str, pd.DataFrame]:
    """Games from the box score / play-by-play endpoints stacked into tables, each row tagged with its game_id:
    `games` (one row per game: date, home_team, home_score, ...), and those of `batting`, `pitching`, `teams`
    (team lines), `plays`, `lineups` (the starting nines: side, slot, player_id, player, pos) and `decisions` (each
    steal, bunt, intentional walk, pinch hitter and pitching change graded) that the games carry."""
    out = {"games": []}
    for g in games:
        gid = g["game_id"]
        out["games"].append(_game_row(g))
        if "decisions" in g:
            out.setdefault("decisions", []).extend(dict(r, game_id=gid) for r in (g["decisions"] or {}).get("plays") or [])
        for part in _GAME_PARTS:
            value = g.get(part)
            if value is None:
                continue
            if part == "lineups":
                rows = [dict(side=side, **b) for side, lineup in value.items() for b in (lineup or {}).get("batters", [])]
            else:
                rows = value if isinstance(value, list) else [r for v in value.values() for r in (v if isinstance(v, list) else [v])]
            out.setdefault(part, []).extend(dict(r, game_id=gid) for r in rows)
    tables = {k: _records(v) for k, v in out.items()}
    tables["games"] = _fixed(tables["games"], columns)
    if "decisions" in tables:
        tables["decisions"] = _fixed(tables["decisions"], _DECISION_COLUMNS).drop(columns="i", errors="ignore")
    if "batting" in tables:
        tables["batting"] = _fixed(tables["batting"], _BATTING_COLUMNS)
    return tables


class Pear:
    """PEARatings data API client.

        from pearatings import Pear
        pear = Pear()                         # key from the PEAR_API_KEY environment variable
        pear = Pear(api_key="...")            # or pass it

    Every method takes keyword-only `sport` ("baseball" | "softball", default "baseball") and `division`
    ("d1" | "d2" | "d3" | "naia" | "juco", default "d1"; NAIA and JUCO are baseball only) unless it exists for one
    division only. JUCO is built on final scores: ratings, stats(), schedules, projections and histories, but no box
    scores, players, rosters, season totals or Lookup (those raise NotFoundError).
    Methods marked with a tier (Plus, Pro, Max) need that tier or higher; on a lower tier they raise TierError.
    The API address comes from `base_url`, else the PEAR_API_URL environment variable, else
    https://api.pearatings.com.

    `wait` (default True): when a call passes your tier's per-minute limit, the client sleeps until the minute
    resets (60 seconds at most) and sends it again, so a loop over teams just runs. The monthly limit is never
    waited on: that raises RateLimitError. Pass wait=False to get RateLimitError for both.

    `retries` (default 2): a call that never reached the API (the connection failed, or the server in front of it
    answered 502 / 503 / 504, as it does for a few seconds while the API restarts) is sent again after 1 second,
    then 3. An error the API itself returns is never retried. retries=0 raises at once.

    `pear.usage` has what the last call's response said your key has left (minute_limit, minute_left, month_limit,
    month_left) and `pear.calls_left` is the month's; reading them is not a call.

    Any method's `season` also takes a list or range of seasons (one call per season); `pear.columns()` says what a
    column means; `find_game()` and `find_player()` return ids.
    """

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None, timeout: float = 60,
                 wait: bool = True, retries: int = 2):
        self.api_key = api_key or os.environ.get("PEAR_API_KEY")
        if not self.api_key:
            raise AuthenticationError("No API key: pass Pear(api_key=...) or set the PEAR_API_KEY environment variable")
        self.base_url = (base_url or os.environ.get("PEAR_API_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.wait = wait
        self.retries = retries
        self.usage: Dict[str, int] = {}
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": self.api_key, "User-Agent": f"pearatings-python/{__version__}"})
        self._team_names: Dict[tuple, List[str]] = {}
        self._simulations = True   # False once the API says this key's tier has no season simulations

    def __repr__(self):
        return f"Pear(base_url={self.base_url!r})"

    def __getattr__(self, name: str):
        if name in _REMOVED:
            raise AttributeError(f"pear.{name}() was removed in pearatings 1.3.0. {_REMOVED[name]}")
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")

    # ------------------------------------------------------------------ plumbing

    def _request(self, method: str, path: str, params: Optional[dict] = None, json: Optional[dict] = None):
        waits = tries = 0
        while True:
            try:
                r = self.session.request(method, f"{self.base_url}/v1/{path}", params=_drop_none(params),
                                         json=_drop_none(json), timeout=self.timeout)
            except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as e:
                if tries >= self.retries:
                    raise PearError(f"Could not reach {self.base_url}: {e}") from e
                time.sleep(_BACKOFF * 3 ** tries)
                tries += 1
                continue
            except requests.RequestException as e:
                raise PearError(f"Could not reach {self.base_url}: {e}") from e
            if r.status_code in _GATEWAY and tries < self.retries and self._detail(r) is None:
                time.sleep(_BACKOFF * 3 ** tries)
                tries += 1
                continue
            if r.status_code != 429:
                break
            after = r.headers.get("Retry-After")
            after = int(after) if after and str(after).isdigit() else None
            if not self.wait or waits == 2 or after is None or after > _MAX_WAIT:
                raise RateLimitError(f"429: {self._detail(r) or r.text or r.reason}", status_code=429, retry_after=after)
            time.sleep(after + 1)
            waits += 1
        left = {name: int(r.headers[h]) for h, name in _USAGE.items() if str(r.headers.get(h, "")).lstrip("-").isdigit()}
        if left:
            self.usage = left
        if r.status_code >= 400:
            detail = self._detail(r) or r.text or r.reason
            tier = r.headers.get("X-Pear-Required-Tier")
            if r.status_code == 403 and tier:
                raise TierError(f"403: {detail}", status_code=403, required_tier=tier)
            raise _ERRORS.get(r.status_code, APIError)(f"{r.status_code}: {detail}", status_code=r.status_code)
        return r

    @staticmethod
    def _detail(r):
        """The API's own error message, or None when the response is not one (a gateway's page)."""
        try:
            body = r.json()
        except ValueError:
            return None
        return body.get("detail") if isinstance(body, dict) else None

    @property
    def calls_left(self) -> Optional[int]:
        """API calls left this month, as of your last call (None before the first one, or for a key without a
        monthly limit). Not an API call; account() has the full picture and is one."""
        return self.usage.get("month_left")

    def get(self, path: str, **params) -> Any:
        """Raw GET of any /v1 path (without the /v1/ prefix); returns the JSON as is, with the API's own names.
        Example: pear.get("baseball/d1/ratings")."""
        return self._request("GET", path, params=params).json()

    def post(self, path: str, body: Optional[dict] = None) -> Any:
        """Raw POST of any /v1 path (without the /v1/ prefix); returns the JSON as is, with the API's own names."""
        return self._request("POST", path, json=body or {}).json()

    @staticmethod
    def _div(sport: str, division: str, others: bool = False) -> str:
        """The path's sport/division. `others`: the method also serves football, basketball and volleyball."""
        sport, division = _sport(sport), division.lower()
        if division not in DIVISIONS.get(sport, ()):
            raise ValueError(f"Unknown sport/division {sport}/{division}; choose from {DIVISIONS}")
        if sport in OTHER_SPORTS and not others:
            raise ValueError(f"{sport} has ratings, preseason, teams, conference_ratings, logo, conference_logo, "
                             "games, schedule, changes, matchup and team_schedule; everything else is baseball and "
                             "softball only")
        return f"{sport}/{division}"

    def _known(self, team: str, where: str, season: Optional[int] = None) -> str:
        """`team` as the API spells it. A name that differs only by case, spaces or punctuation is corrected;
        an unknown one raises NotFoundError naming the closest teams."""
        key = (where, season)
        if key not in self._team_names:
            try:
                self._team_names[key] = self.get(f"{where}/teams", season=season)["teams"]
            except PearError:
                self._team_names[key] = []
        names = self._team_names[key]
        if not names or team in names:
            return team
        same = [n for n in names if _plain(n) == _plain(team)]
        if len(same) == 1:
            return same[0]
        lower = {n.lower(): n for n in names}
        close = [lower[m] for m in difflib.get_close_matches(str(team).lower(), list(lower), n=3, cutoff=0.6)]
        hint = (" Did you mean " + " or ".join(f'"{c}"' for c in close) + "?") if close else ""
        when = f" in {season}" if season else ""
        raise NotFoundError(f'404: No team named "{team}" in {where}{when}.{hint} pear.teams() lists every name.',
                            status_code=404)

    def _for_team(self, call, team: str, where: str, season: Optional[int] = None, empty=None):
        """call(team), with the name checked when it comes back empty or not found: a name that is only spelled
        differently is corrected and sent again, an unknown one raises NotFoundError with the closest names."""
        failed = None
        try:
            out = call(team)
            if empty is None or not empty(out):
                return out
        except NotFoundError as e:
            failed = e
        fixed = self._known(team, where, season)
        if fixed != team:
            return call(fixed)
        if failed is not None:
            raise failed
        return out

    # ------------------------------------------------------------------ your account

    def account(self) -> dict:
        """Your key's tier, its limits (calls per month and per minute), what it `includes`, what each higher tier
        adds (`upgrade_adds`), calls used this month (UTC; resets on the 1st) and subscription status."""
        return self.get("account")

    def billing_portal(self, open_browser: bool = False) -> str:
        """A one-time link to Stripe's customer portal (change tier, cancel, change card, download invoices).
        Returns the link; open_browser=True also opens it in your browser. Paid tiers only."""
        url = self.post("account/portal")["url"]
        if open_browser:
            import webbrowser
            webbrowser.open(url)
        return url

    # ------------------------------------------------------------------ teams and ratings

    def ratings(self, date: Optional[Date] = None, *, sport: str = "baseball", division: str = "d1",
                season: Optional[int] = None, week: Optional[int] = None) -> pd.DataFrame:
        """Every team's Team Strength Rating (`rating`), PCR, RQI, SOS, SOR, WAB, quadrant records, RPI (with its
        SOS and quadrants), KPI, killshots and projected record. Current by default; pass a `date` ("2027-04-18" or
        a date) for the ratings as they stood that day (current season only; Plus tier). attrs: date (of the
        ratings used). Past seasons: stats(season) for the final numbers, daily_ratings() day by day (Max tier).

        Football, basketball and volleyball (sport="football", "mens-basketball", "womens-basketball",
        "womens-volleyball"): `rating` with PEAR's own numbers for the sport (football: offensive_rating,
        defensive_rating, pcr, resume_quality, sos; basketball: adjo, adjd, tempo, pcr, rq, sos, quadrant records,
        form, the four factors, expected points, game control; volleyball: adjo, adjd, adjusted sideout
        percentages, pcr, rq, sos, form, killshots). `season` gives a past season's final ratings, and football's `week` the
        ratings as of a week; they take no `date`. attrs: season, and date or week."""
        where = self._div(sport, division, True)
        if _sport(sport) in OTHER_SPORTS:
            if date is not None:
                raise ValueError(f"ratings(date) is baseball and softball only; {_sport(sport)} takes season= "
                                 "(and football week=)")
            if week is not None and _sport(sport) != "football":
                raise ValueError("week= is football only")
            return _table(self.get(f"{where}/ratings", season=season, week=week), "teams")
        if season is not None or week is not None:
            raise ValueError("ratings(season=, week=) is for football, basketball and volleyball; a past baseball or "
                             "softball season is stats(season)")
        if isinstance(date, _dt.date):
            date = date.isoformat()
        path = f"{where}/ratings" + (f"/{_seg(date)}" if date else "")
        return _table(self.get(path), "teams")

    @_many_seasons
    def preseason(self, season: int, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """A season's preseason ratings: the projection the season started from. D1 baseball has them back to
        2001; D2 and JUCO baseball and softball from 2022; D3 and NAIA baseball from 2023. FBS football from 2015
        (rating with its two parts, preseason_offense and preseason_defense) and basketball from 2022 (men's D1
        from 2017; pre_o and pre_d are the rating's offense and defense parts). FCS football and volleyball have
        none: NotFoundError."""
        df = _table(self.get(f"{self._div(sport, division, True)}/preseason", season=season), "teams")
        same = "rank" in df.columns and "pcr" in df.columns and df["rank"].equals(df["pcr"])
        return df.drop(columns="rank") if same else df

    @_many_seasons
    def stats(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every team's PEAR numbers for a season (default: current): rating and rating_rank, resume, killshots,
        adjusted offense / defense, and (Pro tier) starter / reliever / weekend / midweek staff values. For a
        finished season these are the end-of-season numbers. JUCO has the ratings, resume and schedule numbers, and
        each team's `group` (NJCAA D1 / D2 / D3, CCCAA or NWAC).
        attrs: date, season."""
        return _table(self.get(f"{self._div(sport, division)}/stats", season=season), "stats")

    @_many_seasons
    def season_totals(self, season: Optional[int] = None, *, sport: str = "baseball",
                      division: str = "d1") -> pd.DataFrame:
        """Every team's season totals, the standard box score stats (default: current; a finished season's are its
        final stats): g, ab, h, ba, tb, slg, obp, hbp, rs (runs scored), bb, ip, ra (runs allowed), er, era, whip,
        kp9 / kp7 (strikeouts per 9 / 7 innings), wp9 (walks per 9), k_bb, po, a, e, pct (fielding), hr, 2b, 3b,
        sf, sh (sacrifice bunts), so (the pitchers' strikeouts), ha, hb, pbb (hits, hit batters, walks allowed).
        The counts after pct are empty in D1 baseball before 2021. D1 baseball goes back to 2008, NAIA to 2022; not JUCO. PEAR's own team numbers are in stats(). attrs: date, season, count."""
        drop = "kp7" if sport == "baseball" else "kp9"
        return _fixed(_table(self.get(f"{self._div(sport, division)}/team-stats", season=season), "teams"),
                      [c for c in _TOTALS_COLUMNS if c != drop])

    def teams(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> List[str]:
        """Team names, in the spelling the API uses. A team name you pass that differs only by case, spaces or
        punctuation is corrected for you; an unknown one raises NotFoundError naming the closest teams."""
        return self.get(f"{self._div(sport, division, True)}/teams", season=season)["teams"]

    @_many_seasons
    def combined_ratings(self, season: Optional[int] = None, *, sport: str = "baseball") -> pd.DataFrame:
        """Every division's teams on one rating scale, best first (default: current season): team,
        calibrated_rating, division. Baseball is D1, D2, D3, NAIA and JUCO, since 2022; softball D1, D2 and D3,
        since 2021. A past season's are its final ratings. The gap between two divisions is one number for every
        season, softball's fit on 2025 and 2026 games only."""
        if sport not in ("baseball", "softball"):
            raise ValueError(f"combined_ratings is baseball and softball only, not {sport}")
        return _records(self.get(f"{sport}/combined-ratings", season=season))

    def logo(self, team: str, *, sport: str = "baseball", division: str = "d1", variant: Optional[str] = None) -> bytes:
        """A team's logo as PNG bytes. `variant="dark"` gives the version drawn for dark backgrounds where there
        is one. Save it with open("logo.png", "wb").write(pear.logo("LSU"))."""
        where = self._div(sport, division, True)
        return self._for_team(lambda t: self._request("GET", f"{where}/logo/{_seg(t)}",
                                                      params={"variant": variant}).content, team, where)

    def conference_logo(self, conference: str, *, sport: str = "baseball", division: str = "d1") -> bytes:
        """A conference's logo as PNG bytes. Baseball and softball share one set of D1 logos; football, basketball
        and volleyball have their own for each division, so pass `sport` and `division` for those."""
        if _sport(sport) in OTHER_SPORTS:
            where = self._div(sport, division, True)
            return self._request("GET", f"{where}/conference-logo/{_seg(conference)}").content
        return self._request("GET", f"conference-logo/{_seg(conference)}").content

    def team_info(self, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every team this season: conference, color and alt_color (hex), city and state (D1 baseball), twitter
        (baseball, not JUCO) and `logo` (its API path; logo() fetches it)."""
        return _table(self.get(f"{self._div(sport, division)}/team-info"), "teams")

    @_many_seasons
    def conference_ratings(self, season: Optional[int] = None, *, sport: str = "baseball",
                           division: str = "d1") -> pd.DataFrame:
        """Each conference's strength for a season (default: current; past seasons at the end), strongest first:
        teams, avg_rating, median_rating, best_team and best_team_rating, best_pcr, rank. attrs: season, date."""
        return _table(self.get(f"{self._div(sport, division, True)}/conference-ratings", season=season), "conferences")

    @_many_seasons
    def park_factors(self, season: Optional[int] = None, *, sport: str = "baseball",
                     division: str = "d1") -> pd.DataFrame:
        """Each home park's effect by season (default: every season): `team` (the home team), `park` (runs per plate
        appearance it adds or takes away against a neutral park, from that season's play-by-play), `pa` (the plate
        appearances behind it). Not JUCO. Plus tier."""
        return _table(self.get(f"{self._div(sport, division)}/park-factors", season=season), "parks",
                      {"venue": "team"})

    # ------------------------------------------------------------------ coaches (D1 baseball)

    def coaches(self, *, team: Optional[str] = None) -> pd.DataFrame:
        """Every D1 baseball coach on a staff since 2014, one row per coach, by permanent `coach_id`: coach (the
        name), first_season and last_season on a D1 staff, teams (a list), and the coach's record as a D1 head
        coach from 2014 on: head_seasons, head_wins, head_losses, best_rating_rank (the best final rating rank)
        and head_team (the team coached now; empty for anyone else). `tenures` is a list with one record per head coaching
        tenure: team, first_season (first_season_known False when it began before 2014 and the start isn't
        known), last_season, seasons, wins, losses, best_rating_rank, current. `team` keeps the coaches who have
        been on that team's staff. Two API calls. Plus tier."""
        people = _table(self.get("baseball/d1/coaches"), "coaches", {"name": "coach"})
        if people.empty:
            return people
        by_coach: Dict[str, List[dict]] = {}
        for tenure in self.get("baseball/d1/coach-tenures").get("tenures") or []:
            tenure = _keys(tenure)
            by_coach.setdefault(tenure.pop("coach_id", None), []).append(
                {k: v for k, v in tenure.items() if k != "coach"})
        attrs, own = people.attrs, people["coach_id"].map(lambda c: by_coach.get(c, []))
        for total in ("seasons", "wins", "losses"):
            people[f"head_{total}"] = own.map(lambda ts, k=total: sum(int(t.get(k) or 0) for t in ts))
        people["best_rating_rank"] = own.map(
            lambda ts: min((t["best_rating_rank"] for t in ts if t.get("best_rating_rank") is not None), default=None))
        people["head_team"] = own.map(lambda ts: next((t.get("team") for t in ts if t.get("current")), None))
        people["tenures"] = own
        if team:
            keep = people["teams"].map(lambda teams: team in teams)
            if not keep.any():
                team = self._known(team, "baseball/d1")
                keep = people["teams"].map(lambda teams: team in teams)
            people = people[keep].reset_index(drop=True)
            people.attrs = attrs
        return people

    @_many_seasons
    def head_coaches(self, season: Optional[int] = None, *, team: Optional[str] = None) -> pd.DataFrame:
        """The head coach of every D1 baseball team for a season, or for every season since 2014 when `season` is
        left out: season, team, coach_id, coach, the team's wins and losses and its final rating_rank. `team`
        keeps one team. Plus tier."""
        def call(t):
            return _table(self.get("baseball/d1/head-coaches", season=season, team=t), "head_coaches",
                          {"w": "wins", "l": "losses"})
        if team is None:
            return call(None)
        return self._for_team(call, team, "baseball/d1", season, empty=lambda df: df.empty)

    @_many_seasons
    def staffs(self, season: Optional[int] = None, *, team: Optional[str] = None) -> pd.DataFrame:
        """D1 baseball coaching staffs for a season (default: current), one row per staff member: season, team,
        coach_id, coach, title, role (head, pitching, hitting, assistant, volunteer, staff). `team` keeps one
        team's staff. attrs: season. Plus tier."""
        def call(t):
            df = _table(self.get("baseball/d1/staffs", season=season, team=t), "staffs", {"name": "coach"})
            if len(df) and "season" not in df.columns:
                df.insert(0, "season", df.attrs.get("season"))
            return df
        if team is None:
            return call(None)
        return self._for_team(call, team, "baseball/d1", season, empty=lambda df: df.empty)

    # ------------------------------------------------------------------ projections

    def games(self, date: Optional[Date] = None, *, team: Optional[str] = None, conference: Optional[str] = None,
              season: Optional[int] = None, sport: str = "baseball", division: str = "d1",
              week: Optional[int] = None) -> pd.DataFrame:
        """Games on a date (default: today, or the next day with games) with PEAR's `line`, home_win_prob (0 to
        1) and game quality (`gqi`); `score` once played; `neutral` for a neutral site. Filter by `team` or
        `conference`; with a `season` and no date, that is all of the team's or conference's season. `season`
        defaults to the date's year. home_win_prob is from the newest ratings: for each game's chance as it stood
        before the game see pregame(). attrs: date, count.

        Football, basketball and volleyball: the columns of their schedule() (the projection going into the game as
        pregame_win_prob, pregame_margin and pregame_total, beside the newest ratings' home_win_prob, margin, total
        and line), and the season comes from the date. Football also takes `week` (0 is the postseason)."""
        if isinstance(date, _dt.date):
            date = date.isoformat()
        other = _sport(sport) in OTHER_SPORTS
        if week is not None and _sport(sport) != "football":
            raise ValueError("week= is football only")
        if date and season is None and not other:
            season = int(date[:4])
        where = self._div(sport, division, True)

        def call(t):
            return _table(self.get(f"{where}/games", date=date, team=t, conference=conference, season=season,
                                   week=week), "games")
        df = call(team)
        if team and season is not None and date is None:
            if not len(df) or not (df["home_team"].eq(team) | df["away_team"].eq(team)).any():
                fixed = self._known(team, where, season)
                df = call(fixed) if fixed != team else df
        if other:
            return df
        if "location" in df.columns:   # the API's Home / Away here says nothing: home_team and away_team do
            attrs = df.attrs
            df.insert(list(df.columns).index("location"), "neutral", df["location"] == "Neutral")
            df = df.drop(columns="location")
            df.attrs = attrs
        return _fixed(df, _GAMES_COLUMNS)

    @_many_seasons
    def schedule(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every game of a season (default: current) in one call, oldest first: game_id, date, time,
        home_team, away_team, neutral, scores once played, PEAR's line (`spread` as a number, `line` as text),
        home_win_prob, pregame_win_prob, gqi, conference_game, hits and errors (not JUCO), and `media` (a list of the outlets
        showing it: outlet, media_type). When a side is a member of another division of the sport,
        home_other_division and home_other_team (or away_) say which division and its name there, and the row's
        line and home_win_prob are on the all-divisions scale. Every season and division has the same columns: one
        with nothing to show (hits and ballpark in JUCO, `time` in most past seasons) is empty. attrs: season, count.

        pregame_win_prob is the home team's chance going into the game, the one to test predictions on;
        home_win_prob, spread and line are from the newest ratings, which already count a finished game's result.

        Football, basketball and volleyball: game_id, date, time, home_team, away_team and their conferences,
        neutral, conference_game, status, scores, the park and media, with the projection twice: pregame_win_prob,
        pregame_margin and pregame_total as they stood going into the game (a finished game: from the ratings both
        teams took into it), and home_win_prob, margin, total and line from the newest ratings. Margins are the
        home side's. Football has week and postseason, and its pregame columns start in 2026; volleyball's scores
        are sets won, with set_scores, its margin points per set."""
        df = _table(self.get(f"{self._div(sport, division, True)}/schedule", season=season), "games")
        return df if _sport(sport) in OTHER_SPORTS else _fixed(df, _SCHEDULE_COLUMNS)

    @_many_seasons
    def pregame(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every game of a season (default: current) as PEAR projected it from the ratings both teams took into it,
        oldest first: game_id, date, home_team, away_team, neutral, home_win_prob (0 to 1), `margin` (projected home
        runs less away runs) and `total` (both teams' runs). No result is known to it; join schedule() on game_id for
        the scores. Null for a finished game against a team outside the division; JUCO has no `total`. attrs: season, count.
        Plus tier."""
        return _table(self.get(f"{self._div(sport, division)}/pregame", season=season), "games")

    def preview(self, game_id: str) -> dict:
        """One game before it is played, in one call, by PEAR game id: date, time, neutral, conference_game,
        finished, `where` (venue, city, state), `media` (a DataFrame), `projection` (home_win_prob, margin, total),
        and for `home` and `away` a dict each: team, wins, losses, `ratings`, `form`, `factors` and `recent_starts`
        (a DataFrame: its last 5 starting pitchers and the days since each last pitched: starts made, not a forecast
        of who pitches). A finished game is shown as it stood that morning, without form and factors. JUCO games have no
        form, factors or starters. Pro tier."""
        out = _frames(self.get(f"{_game_path(game_id)}/preview/{_seg(game_id)}"))
        for side in ("home", "away"):
            if isinstance(out.get(side), dict):
                out[side] = {k: _keys(v) if isinstance(v, dict) else v for k, v in out[side].items()}
        for table in ("media",):
            if isinstance(out.get(table), list):
                out[table] = pd.DataFrame()
        return out

    def changes(self, since: Date, season: Optional[int] = None, *, sport: str = "baseball",
                division: str = "d1") -> pd.DataFrame:
        """The games that changed since a date or time (UTC unless it carries an offset), one row per game, oldest
        change first: game_id, `changes` (a list: added, removed, rescheduled, teams, site, final, score, called_off,
        box_score), changed_at, and the game as it stood then (date, time, home_team, away_team, neutral, status,
        home_score, away_score). Football, basketball and volleyball keep the log for the season in progress only
        and have no box_score change.

        attrs: as_of (pass it as the next call's `since`), tracked_since (when the log starts) and complete (False
        when `since` is before that: fetch everything once).

            new = pear.changes(last)
            last = new.attrs["as_of"]"""
        if isinstance(since, _dt.date):
            since = since.isoformat()
        return _table(self.get(f"{self._div(sport, division, True)}/changes", since=since, season=season), "games")

    def matchup(self, away: str, home: str, *, neutral: bool = False, season: Optional[int] = None,
                sport: str = "baseball", division: str = "d1") -> dict:
        """Projected line and win probabilities for any two teams: spread, line, home_win_prob and away_win_prob
        (0 to 1), gqi, home_rating, away_rating. Football, basketball and volleyball: `margin` (the home side's) in
        place of spread, with total, home_pts and away_pts (volleyball: set_score_probs, margin in points per
        set)."""
        where = self._div(sport, division, True)

        def call(away, home):
            return self.post(f"{where}/matchup", {"away_team": away, "home_team": home, "neutral": neutral,
                                                  "season": season})
        try:
            out = call(away, home)
        except NotFoundError as failed:
            fixed = self._known(away, where, season), self._known(home, where, season)
            if fixed == (away, home):
                raise failed
            out = call(*fixed)
        out = _keys(out)
        if _sport(sport) in OTHER_SPORTS:
            return out
        for side in ("home_win_prob", "away_win_prob"):
            if isinstance(out.get(side), (int, float)):
                out[side] = round(out[side] / 100, 4)
        return out

    @_many_seasons
    def team_schedule(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                      division: str = "d1") -> pd.DataFrame:
        """A team's full season, one row per game with its projection or result: date, opponent, location (home,
        away, neutral), scores, result, team_win_prob, line, gqi, the opponent's pcr and rating rank, line score,
        game_id. attrs: team, date (of the data).

        Football, basketball and volleyball: every game from the team's side: opponent and its ranks, location,
        won, team_score, opponent_score, and the projection twice: pregame_win_prob, pregame_margin and
        pregame_total as they stood going into the game, win_prob, margin, total and line from the newest
        ratings. attrs: team, season."""
        where = self._div(sport, division, True)
        df = self._for_team(lambda t: _table(self.post(f"{where}/team-schedule", {"team_name": t, "season": season}),
                                             "schedule"), team, where, season, empty=lambda df: df.empty)
        if "location" in df.columns:
            df["location"] = df["location"].str.lower()
        return df if _sport(sport) in OTHER_SPORTS else _fixed(df, _TEAM_SCHEDULE_COLUMNS)

    @_many_seasons
    def team_game_log(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                      division: str = "d1") -> pd.DataFrame:
        """A team's season game by game (default: current): opponent, location, result, team_score, opp_score,
        pregame_win_prob (its chance going in), win_prob and PEAR's line (from the newest ratings, which count the
        result), gqi, and from play-by-play (not JUCO) xr, opp_xr, win_exp (postgame win expectancy), excitement, game_control
        and control_plus. season_game_logs() is every team's. attrs: team, season. Pro tier."""
        where = self._div(sport, division)
        return self._for_team(
            lambda t: _table(self.get(f"{where}/team/{_seg(t)}/game-log", season=season), "games",
                             {"venue": "location", "runs": "team_score", "opp_runs": "opp_score"}),
            team, where, season)

    def simulate_wins(self, team: str, *, rating: Optional[float] = None, num_simulations: Optional[int] = None,
                      conference_only: bool = False, sport: str = "baseball", division: str = "d1") -> dict:
        """Simulate the rest of a team's season: expected_wins, min_wins, max_wins, and the `distribution` of final
        win totals (wins, probability on 0 to 1). Pass `rating` to see the effect of a different team rating.
        Pro tier."""
        where = self._div(sport, division)
        out = self._for_team(
            lambda t: self.post(f"{where}/simulate-wins", {"team_name": t, "rating": rating,
                                                           "num_simulations": num_simulations,
                                                           "conference_only": conference_only}), team, where)
        out = _attrs(out)
        dist = _records(out.get("distribution"))
        if "probability" in dist.columns:
            dist["probability"] = dist["probability"] / 100
        out["distribution"] = dist
        return out

    def projections(self, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """The projected season, one row per team: conference, rating, pcr, pcr_score, sos, rpi, the record so far
        (wins, losses, conf_wins, conf_losses) and the projected final record (projected_wins, projected_losses,
        projected_conf_wins, projected_conf_losses).

        On the Pro tier the day's season simulation is joined on (one more API call): projected_pcr and
        projected_pcr_score, projected_rating, projected_resume_quality, projected_sos, the average record over
        the simulations (avg_wins, avg_losses, avg_conf_wins, avg_conf_losses), field_prob (the share of
        simulations that end in the tournament field, 0 to 1), in_tournament, and where the division has a
        projected bracket seed, regional and is_host.

        attrs: date, and on Pro generated_date, simulations, bubble_pcr, last_four_in, first_four_out,
        next_four_out, automatic_qualifiers."""
        where = self._div(sport, division)
        view = self.get(f"{where}/conference-view")
        df = _records([t for conf in view["conferences"] for t in conf["teams"]], _PROJECTION)
        attrs = {"date": _iso(view.get("date"))}
        sim = None
        if self._simulations:
            try:
                sim = self.get(f"{where}/season-projection")
            except TierError:
                self._simulations = False
            except (NotFoundError, APIError):
                pass
        if sim:
            pcr = sim.get("projected_pcr") or {}
            teams = _records(pcr.get("teams"), _SIMULATED)
            if len(teams) and len(df):
                teams = teams.drop(columns=[c for c in teams.columns if c == "conference" or "record" in c])
                if "field_prob" in teams.columns:
                    teams["field_prob"] = teams["field_prob"] / 100
                df = df.merge(teams, on="team", how="left")
            outlook = sim.get("tournament_outlook") or {}
            attrs.update(generated_date=sim.get("generated_date"),
                         **{k: pcr[k] for k in ("simulations", "bubble_pcr") if k in pcr},
                         **{k: outlook[k] for k in ("last_four_in", "first_four_out", "next_four_out",
                                                    "automatic_qualifiers") if k in outlook})
        df.attrs = attrs
        return df

    # ------------------------------------------------------------------ players

    @_many_seasons
    def players(self, season: Optional[int] = None, *, side: str = "hitting", sort: Optional[str] = None,
                order: Optional[str] = None, conferences: Union[None, str, Iterable[str]] = None,
                positions: Union[None, str, Iterable[str]] = None, search: Optional[str] = None,
                limit: Optional[int] = 200, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Player leaderboard for a season (default: the newest season with player stats): `side` "hitting" or
        "pitching", sorted by `sort` (a stat column, any case: "hr", "p_era"; default prv) in `order` ("asc" |
        "desc"). Filters: `conferences`, `positions` (hitting: C, IF, OF, UT, DH), `search` (player or team name).
        Returns the top `limit` players (default 200, one API call); limit=None fetches every matching player,
        200 per call. Not JUCO. attrs: total, season. Plus tier."""
        path = f"{self._div(sport, division)}/players"
        params = {"season": season, "side": side, "sort": _PLAYER_SORT.get(str(sort).lower(), sort) if sort else None,
                  "order": order, "conferences": _csv(conferences), "pos": _csv(positions), "q": search}
        pages, offset = [], 0
        while True:
            page = min(_PAGE, limit - offset) if limit else _PAGE
            data = self.get(path, **params, offset=offset, limit=page)
            newest = data.get("latest_season")
            if season is None and not data["players"] and newest and newest != data.get("season"):
                params["season"] = season = newest   # before a season's first games: the newest one with stats
                continue
            pages.extend(data["players"])
            offset += len(data["players"])
            if not data["players"] or offset >= data["total"] or (limit and offset >= limit):
                break
        data["players"] = pages
        return _table(data, "players")

    @_many_seasons
    def roster(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
               division: str = "d1") -> pd.DataFrame:
        """A team's players for a season with their season stats (hitting, pitching `p_*`, fielding `f_*`) and
        roster details. Before a season starts: next season's roster with each player's status. Not JUCO.
        attrs: team, season, returning. Plus tier."""
        where = self._div(sport, division)
        return self._for_team(lambda t: _table(self.get(f"{where}/roster", team=t, season=season), "players"),
                              team, where, season, empty=lambda df: df.empty)

    def player_search(self, name: str, *, sport: str = "baseball") -> pd.DataFrame:
        """Players (any season, any division) whose name contains every word of `name`, newest first, up to 100:
        player_id (for player()), player, position, bats_throws, last_team, last_season. attrs: total. Plus tier."""
        if sport not in DIVISIONS:
            raise ValueError(f"Unknown sport {sport}")
        return _table(self.get(f"{sport}/players/search", q=name), "players", {"name": "player"})

    @_many_seasons
    def returning(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Each team's returning production for the coming season (default: current), from its roster (D1 baseball
        since 2015, the other divisions from 2027; not JUCO): player counts by status, last season's hitting /
        pitching runs above average of the players it has (hit_raa, pitch_raa; _ret returners, _tr transfers), the share of at-bats / innings returning (ret_ab,
        ret_ip) or added (added_ab, added_ip), and ranks. attrs: season. Plus tier."""
        return _table(self.get(f"{self._div(sport, division)}/returning", season=season), "teams")

    @_many_seasons
    def team_splits(self, season: Optional[int] = None, *, start: Optional[Date] = None, end: Optional[Date] = None,
                    site: Optional[str] = None, conference_games: Optional[bool] = None,
                    opponent_rank: Optional[int] = None, team: Optional[str] = None, sport: str = "baseball",
                    division: str = "d1") -> pd.DataFrame:
        """Every team's totals over only some of a season's games (default: current season): from `start` to `end`,
        at one `site` ("home", "away", "neutral"), in `conference_games` (True, or False for the others), against
        teams ranked `opponent_rank` or higher by rating (50: the top 50). Conditions add up. Record (g, wins,
        losses, ties), runs (r, ra), expected runs (xr, xra over xr_games), the batting line and the opponents'
        (opp_). Added up from the box scores. Not JUCO. attrs: season, filters, count. Pro tier."""
        return self._splits("teams", season, start, end, site, conference_games, opponent_rank, team, sport, division)

    @_many_seasons
    def player_splits(self, season: Optional[int] = None, *, side: str = "hitting", start: Optional[Date] = None,
                      end: Optional[Date] = None, site: Optional[str] = None, conference_games: Optional[bool] = None,
                      opponent_rank: Optional[int] = None, team: Optional[str] = None, sport: str = "baseball",
                      division: str = "d1") -> pd.DataFrame:
        """Every player's totals over only some of a season's games, with team_splits()' conditions; `side`
        "hitting" or "pitching" (p_ columns, as players() names them). Added up from the box scores, so with no
        condition a line can differ a little from players(), the schools' own season totals. Not JUCO. attrs:
        season, filters, count. Pro tier."""
        if side not in ("hitting", "pitching"):
            raise ValueError('side must be "hitting" or "pitching"')
        return self._splits("players", season, start, end, site, conference_games, opponent_rank, team, sport,
                            division, side=side)

    def _splits(self, what, season, start, end, site, conference_games, opponent_rank, team, sport, division, **more):
        where = self._div(sport, division)
        day = lambda d: d.isoformat() if isinstance(d, _dt.date) else d
        only = None if conference_games is None else str(bool(conference_games)).lower()

        def call(t):
            return _table(self.get(f"{where}/splits/{what}", season=season, start=day(start), end=day(end), site=site,
                                   conference_games=only, opponent_rank=opponent_rank, team=t, **more), what,
                          {"w": "wins", "l": "losses", "t": "ties"})
        return call(None) if team is None else self._for_team(call, team, where, season, empty=lambda df: df.empty)

    @_many_seasons
    def times_through_order(self, season: Optional[int] = None, *, team: Optional[str] = None,
                            sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Times through the order by team (default: current season), three rows a `side`: "bat" is its hitters the
        first, second and third (or later) time they face a game's starting pitcher, "pit" its own starters.
        `tto` 1 to 3, pa, ab, h, tb, bb (walks and hit batters), sf, k, avg, obp, slg, ops, k_pct, bb_pct and
        `value` (runs, from the hitting side). Not JUCO. attrs: season, count. Pro tier."""
        where = self._div(sport, division)

        def call(t):
            return _table(self.get(f"{where}/times-through-order", season=season, team=t), "teams")
        return call(None) if team is None else self._for_team(call, team, where, season)

    @_many_seasons
    def portal(self, season: Optional[int] = None, *, team: Optional[str] = None) -> pd.DataFrame:
        """D1 baseball: every player on a new team's roster for the coming season, status "transfer" (from another
        D1 team: last_team, last_season) or "outside_d1" (previous_school), with last D1 season pa / prv and
        pitching outs / prv (p_). Filter by the new `team`. attrs: season. Plus tier."""
        def call(t):
            return _table(self.get("baseball/d1/portal", season=season, team=t), "players")
        if team is None:
            return call(None)
        return self._for_team(call, team, "baseball/d1", empty=lambda df: df.empty)

    def player(self, player_id: str, *, sport: str = "baseball") -> dict:
        """One player by id (the `player_id` column of roster() / players() / player_search()): player (the name),
        position, handedness, bio, `seasons` (season lines) and `games` (game-by-game lines, batting_ and
        pitching_ columns). Plus tier."""
        if sport not in DIVISIONS:
            raise ValueError(f"Unknown sport {sport}")
        out = _frames(self.get(f"{sport}/player/{_seg(player_id)}"))
        games = out.get("games")
        if isinstance(games, pd.DataFrame):   # a game with no batting (or pitching) line leaves an empty column
            again = [c for c in games if c in ("batting_team", "batting_opponent", "pitching_team", "pitching_opponent")]
            out["games"] = games.drop(columns=again + [c for c in ("batting", "pitching") if c in games and games[c].isna().all()])
        return {("player" if k == "name" else k): v for k, v in out.items()}

    # ------------------------------------------------------------------ box scores and play-by-play

    def box_score(self, game_id: str) -> dict:
        """One game's box score by PEAR game id (the `game_id` column of games() / schedule() / team_schedule()):
        `game` (a nested dict: date, neutral, home and away with team, score, hits, errors, innings, and expected
        runs) and DataFrames `batting`, `pitching` (both teams; `side` says which; each pitcher's `role`: starter,
        first_relief, middle_relief or closer), `teams` (team lines) and `lineups` (each side's starting nine: slot,
        player_id, player, pos; the starting pitcher is the pitching row whose role is "starter"). Sport and
        division come from the id. Pro tier."""
        return self._game(game_id, "box-score")

    def play_by_play(self, game_id: str) -> pd.DataFrame:
        """One game's plays, in order: the play's `text`, batter (hitter, hitter_id), pitcher, base-out state before
        and after, home_win_prob after it, and what happened on it:
        - `event`: 1B 2B 3B HR, K, BB, IBB, HBP, CI, E, FC, DP, SF, SH, OUT for a plate appearance; SB, CS, PO, WP,
          PB, BK, DI, RUN (any other advance or out on the bases) for a baserunning play; None on a substitution.
        - `balls`, `strikes`: the count the last pitch was thrown on; `pitch_sequence`: the pitches before a ball in
          play, or all of them (B ball, K called strike, S swinging strike, F foul, H hit by pitch); `pitches`: how
          many the plate appearance took. None where the scorer didn't record pitches.
        - `contact`: ground, fly, line, pop or bunt, when the play says (nearly every out in play, few hits).
        - `fielders`: a list of {pos, player_id, player} for each fielder the play names, in the order written
          (`plays.explode("fielders")` gives one row per fielder).
        attrs: the game (date, home, away, pregame win probability, Excitement Index). Pro tier."""
        data = self.get(f"{_game_path(game_id)}/play-by-play/{_seg(game_id)}")
        return _table(data, "plays")

    def game(self, game_id: str) -> dict:
        """One game, everything: box_score() plus `plays` (play_by_play()). Pro tier."""
        return self._game(game_id, "game")

    def _game(self, game_id: str, endpoint: str) -> dict:
        data = self.get(f"{_game_path(game_id)}/{endpoint}/{_seg(game_id)}")
        tables = _box_tables([data])
        tables.pop("games")
        tables.pop("decisions", None)
        return {"game": _keys({k: v for k, v in data.items() if k not in _GAME_PARTS}), **tables}

    @_many_seasons
    def team_box_scores(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                        division: str = "d1") -> Dict[str, pd.DataFrame]:
        """Every box score of a team's season (default: current) in one call, stacked into DataFrames tagged with
        `game_id`: `games` (one row per game: home_team, home_score, ...), `batting`, `pitching`, `teams` (team
        lines). Pro tier."""
        return self._team_games(team, season, "box-scores", sport, division)

    @_many_seasons
    def team_play_by_play(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                          division: str = "d1") -> pd.DataFrame:
        """Every play of a team's season (default: current) in one call, one row per play tagged with `game_id`.
        attrs: team, season, games (one record per game: date, teams, score). Pro tier."""
        tables = self._team_games(team, season, "play-by-play", sport, division)
        plays = tables.get("plays", pd.DataFrame())
        plays.attrs = {"team": tables["games"].attrs.get("team"), "season": tables["games"].attrs.get("season"),
                       "games": tables["games"].to_dict("records")}
        return plays

    @_many_seasons
    def team_games(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                   division: str = "d1") -> Dict[str, pd.DataFrame]:
        """team_box_scores() plus `plays`: every game of a team's season, everything, in one call. Pro tier."""
        return self._team_games(team, season, "games", sport, division)

    @_many_seasons
    @_many_seasons
    def season_box_scores(self, season: int, *, tables: Iterable[str] = _SEASON_TABLES,
                          sport: str = "baseball", division: str = "d1") -> Dict[str, pd.DataFrame]:
        """Every box score of a division's season, one API call per table: DataFrames `batting`,
        `pitching` (with each pitcher's `role`), `teams` (team lines) and `lineups` (each side's starting nine), as
        box_score() gives them, every row with `game_id` and `date`. `tables` picks which to fetch. A D1 season is
        about 8,500 games (240,000 batting lines); the files are refreshed when the data updates, so a game finished
        today arrives with the next update. schedule(season) has the games themselves. Not JUCO. Pro tier."""
        where = self._div(sport, division)
        tables = [tables] if isinstance(tables, str) else list(tables)
        unknown = [t for t in tables if t not in _SEASON_TABLES]
        if unknown:
            raise ValueError(f"Unknown table {unknown[0]!r}: choose from {_SEASON_TABLES} (plays: season_play_by_play())")
        return {t: self._season_file(where, season, t) for t in tables}

    @_many_seasons
    def season_play_by_play(self, season: int, *, sport: str = "baseball",
                            division: str = "d1") -> pd.DataFrame:
        """Every play of a division's season in one API call, one row per play with `game_id` and
        `date` and play_by_play()'s columns (text, base-out state, event, balls, strikes, pitch_sequence, pitches,
        contact, fielders, home_win_prob). A D1 season is about 850,000 plays: a 32 MB download and about 400 MB as
        a DataFrame. Refreshed when the data updates. Not JUCO. attrs: season. Pro tier."""
        return self._season_file(self._div(sport, division), season, "plays")

    @_many_seasons
    def season_game_logs(self, season: int, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """team_game_log() for every team of a division in one call: a row a team a game, with `team`. Seasons
        before box scores, and JUCO, have the scores and ratings columns only. attrs: season. Pro tier."""
        df = self._season_file(self._div(sport, division), season, "game_logs")
        return df.rename(columns={"venue": "location", "runs": "team_score", "opp_runs": "opp_score"})

    @_many_seasons
    def season_pitching_outings(self, season: int, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every pitching appearance of a division's season in one call: game_id, date, team, player_id, player,
        role, series_game, pitches, estimated (the count is an estimate), outs, days_rest. Not JUCO. attrs: season.
        Pro tier."""
        return self._season_file(self._div(sport, division), season, "outings")

    @_many_seasons
    def season_fielding(self, season: int, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Who played where in every game of a division's season, one call, a row a player, position and game:
        game_id, date, team, player_id, player, pos, started, outs (made while he was there), touches. Not JUCO.
        attrs: season. Pro tier."""
        return self._season_file(self._div(sport, division), season, "fielding")

    def _season_file(self, where: str, season: int, table: str) -> pd.DataFrame:
        r = self._request("GET", f"{where}/season/{int(season)}/{table}")
        df = _tidy(pd.read_csv(io.BytesIO(r.content), dtype={"player_id": str, "jersey": str}, low_memory=False))
        if table == "batting":
            df = _fixed(df, _BATTING_COLUMNS)
        if "fielders" in df.columns:
            df["fielders"] = df["fielders"].map(lambda cell: _json.loads(cell) if isinstance(cell, str) else [])
        df.attrs = {"season": int(season)}
        return df

    @_many_seasons
    def team_pitching_usage(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                            division: str = "d1") -> Dict[str, pd.DataFrame]:
        """How a team used its pitchers over a season (default: current), every pitcher: DataFrames `games` (date,
        opponent, site "@" / "N" / "", won, runs, runs_allowed, pitches: the whole staff's), `pitchers` (g, gs,
        first_relief, middle_relief, closer, ip, pitches, max_pitches, back_to_back) and `outings` (one row per
        appearance: player_id, player, game_id, date, role, series_game, pitches, estimated, outs, days_rest).
        attrs: team, season. Pro tier."""
        data = self._team_part(team, season, "pitching-usage", sport, division)
        pitchers = data["pitchers"]
        return _season_tables(data, games=data["games"],
                              pitchers=[{k: v for k, v in p.items() if k != "outings"} for p in pitchers],
                              outings=[{"player_id": p["player_id"], "player": p["player"], **o}
                                       for p in pitchers for o in p["outings"]])

    @_many_seasons
    def team_lineups(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                     division: str = "d1") -> Dict[str, pd.DataFrame]:
        """A team's starting lineups and starting pitchers over a season (default: current): DataFrames `games`
        (game_id, date, opponent, pitcher_id, pitcher), `lineups` (one row per game and slot: game_id, date,
        opponent, slot, player_id, player, pos), `batters` (each hitter's starts: gs, then pos_c ... pos_dh by
        position and slot_1 ... slot_9 by lineup slot) and `pitchers` (each starting pitcher's gs). attrs: team,
        season. Pro tier."""
        data = self._team_part(team, season, "lineups", sport, division)
        games = [{**{k: v for k, v in g.items() if k not in ("pitcher", "batters")},
                  "pitcher_id": (g.get("pitcher") or {}).get("player_id"), "pitcher": (g.get("pitcher") or {}).get("player")}
                 for g in data["games"]]
        lineups = [{"game_id": g["game_id"], "date": g["date"], "opponent": g["opponent"], **b}
                   for g in data["games"] for b in g["batters"]]
        batters = [{"player_id": b["player_id"], "player": b["player"], "gs": b["gs"],
                    **{f"pos_{p}": n for p, n in b["positions"].items()}, **{f"slot_{n}": c for n, c in b["slots"].items()}}
                   for b in data["batters"]]
        out = _season_tables(data, games=games, lineups=lineups, batters=batters, pitchers=data["pitchers"])
        df = out["batters"]
        positions = [c for c in df.columns if c.startswith("pos_")]
        counts = ([f"pos_{p}" for p in _FIELD_ORDER if f"pos_{p}" in positions]
                  + [c for c in positions if c[4:] not in _FIELD_ORDER]
                  + [f"slot_{n}" for n in range(1, 10) if f"slot_{n}" in df.columns])
        if len(df):
            out["batters"] = df[["player_id", "player", "gs"] + counts].fillna({c: 0 for c in counts}).astype({c: int for c in counts})
            out["batters"].attrs = df.attrs
        return out

    @_many_seasons
    def team_fielding(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                      division: str = "d1") -> pd.DataFrame:
        """A team's fielding by position over a season (default: current), one row per player and position: g, gs,
        outs and innings there (from the play-by-play, which follows every substitution, so a player who moved
        mid-game counts at each position), touches (plays naming his position while he was there), and po, a, e,
        fpct from the box scores of the games where that was his only position (box_games of them). attrs: team,
        season. Pro tier."""
        return _table(self._team_part(team, season, "fielding", sport, division), "fielding")

    def _team_part(self, team, season, endpoint, sport, division) -> dict:
        where = self._div(sport, division)
        return self._for_team(
            lambda t: self.get(f"{where}/team/{_seg(t)}/{endpoint}" + (f"/{int(season)}" if season else "")),
            team, where, season)

    @_many_seasons
    def run_expectancy(self, season: Optional[int] = None, *, sport: str = "baseball",
                       division: str = "d1") -> pd.DataFrame:
        """A season's run expectancy matrix (default: newest): bases ("100" = runner on first), outs, re (expected
        runs to the end of the inning), plays. Not JUCO. attrs: season. Pro tier."""
        return _table(self.get(f"{self._div(sport, division)}/run-expectancy", season=season), "matrix")

    def _team_games(self, team, season, endpoint, sport, division) -> Dict[str, pd.DataFrame]:
        where = self._div(sport, division)

        def call(t):
            data = self.get(f"{where}/team/{_seg(t)}/{endpoint}" + (f"/{int(season)}" if season else ""))
            tables = _box_tables(data["games"], _FULL_GAME_COLUMNS if endpoint == "games" else _BOX_GAME_COLUMNS)
            tables["games"].attrs = {"team": data["team"], "season": data["season"]}
            return tables
        return self._for_team(call, team, where, season)

    # ------------------------------------------------------------------ finding ids and columns

    def find_game(self, team: str, date: Date, *, game: Optional[int] = None, sport: str = "baseball",
                  division: str = "d1") -> str:
        """The PEAR game id of a team's game on a date ("2026-04-18" or a date), for box_score() / play_by_play() /
        game(). On a doubleheader day pass game=1 or 2 (in the order games() lists them); without it a day with two
        games raises ValueError naming both ids. NotFoundError when the team has no game that day. One API call."""
        if isinstance(date, _dt.date):
            date = date.isoformat()
        where = self._div(sport, division)
        season = int(str(date)[:4])

        def call(t):   # the API's `team` finds part of a name too: "Union" is not "Union (KY)"
            df = self.games(date, team=t, season=season, sport=sport, division=division)
            if not len(df):
                return df
            mine = df[df["home_team"].map(_plain).eq(_plain(t)) | df["away_team"].map(_plain).eq(_plain(t))]
            mine.attrs = df.attrs
            return mine
        found = self._for_team(call, team, where, season, empty=lambda df: df.empty)
        if found.empty or found.attrs.get("date") not in (None, date) or "game_id" not in found.columns:
            raise NotFoundError(f'404: No game for "{team}" on {date}. pear.team_schedule("{team}", {season}) lists '
                                f"its games.", status_code=404)
        ids = [g for g in found["game_id"] if isinstance(g, str)]
        if game is not None:
            if not 1 <= int(game) <= len(ids):
                raise ValueError(f"{team} has {len(ids)} game(s) on {date}: game={game} is not one of them")
            return ids[int(game) - 1]
        if len(ids) != 1:
            raise ValueError(f"{team} has {len(ids)} games on {date} ({', '.join(ids)}): pass game=1 or game=2")
        return ids[0]

    def find_player(self, name: str, *, team: Optional[str] = None, season: Optional[int] = None,
                    sport: str = "baseball", division: str = "d1") -> str:
        """The PEAR player id of the player called `name` (every word must be in the player's name, any case), for player().
        With a `team` it looks on that team's roster (`season` default: current), so `division` matters; without
        one it searches every season and division of the sport. When several players match and none has exactly
        that name, raises ValueError listing them: add a word, or a team. NotFoundError when none does. One API
        call. Plus tier."""
        words = str(name).casefold().split()
        if team is not None:
            found = self.roster(team, season, sport=sport, division=division)
            found = found[found["player"].map(lambda n: all(w in str(n).casefold() for w in words))] if len(found) else found
            show = [c for c in ("player", "team", "position", "class") if c in found.columns]
        else:
            found = self.player_search(name, sport=sport)
            show = [c for c in ("player", "last_team", "last_season") if c in found.columns]
        if found.empty:
            where = f' on the roster of "{team}"' if team else ""
            raise NotFoundError(f'404: No player matching "{name}"{where}.', status_code=404)
        exact = found[found["player"].map(lambda n: str(n).casefold() == str(name).casefold())]
        if len(exact) == 1:
            found = exact
        if len(found) != 1:
            listed = "; ".join(f"{r['player_id']} " + ", ".join(str(r[c]) for c in show)
                               for r in found.head(10).to_dict("records"))
            raise ValueError(f'{len(found)} players match "{name}": {listed}. Add a word of the name, or team=.')
        return found["player_id"].iloc[0]

    @staticmethod
    def columns(of: Union[None, str, pd.DataFrame, Iterable[str]] = None) -> pd.DataFrame:
        """What columns mean, as a DataFrame of `column` and `meaning`. Not an API call.
        - columns(df): every column of a table you fetched, in its order (`meaning` is blank for one with no entry).
        - columns("era"): every entry whose name or meaning contains the text.
        - columns(): the whole dictionary.
        Names that follow a rule are worked out: `x_rank` is the rank of `x`, `p_x` the pitching `x`, `opp_x` the
        opponent's, `d_x` what the defense allowed."""
        return _describe(of)

    # ------------------------------------------------------------------ history

    def history(self, team: Optional[str] = None, *, division: str = "d1") -> pd.DataFrame:
        """Baseball end-of-season numbers for every season on record.
        - With a `team`: its season, rating, rating_rank, pcr and rpi, under every name it has had. attrs: team.
        - Without one (D1 only): every team's every season since 1999 in one table: team, season, conference,
          rating, wab, rqi, sos, wins, losses, record."""
        where = self._div("baseball", division)
        if team is None:
            if where != "baseball/d1":
                raise ValueError("Every team at once is D1 baseball only; pass a team for another division")
            return _table(self.get("baseball/d1/historical-table"), "data")
        return self._for_team(lambda t: _table(self.get(f"{where}/history", team=t), "history"), team, where)

    def tournament_history(self, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Past national tournament results by season (none for JUCO): season, champion, runner_up, teams, mop."""
        return _table(self.get(f"{self._div(sport, division)}/tournament-history"), "years")

    def daily_ratings(self, date: Date, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every team's `rating`, rqi and `resume_quality`, sos, remsos, pcr and `pcr_score` as they
        stood on `date`, any day of a finished season on the current rating (rqi, sos, remsos, pcr are ranks):
        D1 baseball since 1999 (no 2020), D3, NAIA and JUCO baseball since 2022, D2 baseball and softball since 2021.
        A day counts every game before it; a day after no games gives the newest earlier day. attrs: date (of the numbers used), season. Max tier."""
        if isinstance(date, _dt.date):
            date = date.isoformat()
        return _table(self.get(f"{self._div(sport, division)}/daily-ratings/{_seg(date)}"), "teams")

    @_many_seasons
    def team_daily_ratings(self, team: str, season: int, *, sport: str = "baseball",
                           division: str = "d1") -> pd.DataFrame:
        """One team's finished season day by day, oldest first, with daily_ratings()'s columns and
        `date`. attrs: team, season. Max tier."""
        where = self._div(sport, division)
        return self._for_team(
            lambda t: _table(self.get(f"{where}/team/{_seg(t)}/daily-ratings", season=season), "days"),
            team, where, season)

    # ------------------------------------------------------------------ lookup

    def lookup_fields(self, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every Lookup field in one table: kind (game | team | bat | pit), key (what a condition's `field`
        takes, exactly as spelled), label, group, unit. Not JUCO. Pro tier."""
        fields = self.get(f"{self._div(sport, division)}/lookup-options")["fields"]
        return _records([dict(f, kind=kind) for kind, rows in fields.items() for f in rows])

    def lookup(self, season_from: int, season_to: Optional[int] = None, *, mode: str = "games", role: str = "bat",
               conditions: Optional[List[dict]] = None, match: str = "all", team: Optional[str] = None,
               sort: Optional[str] = None, desc: bool = True, limit: int = 50, offset: int = 0,
               sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Search games (`mode="games"`) or player games (`mode="players"`, `role` "bat" | "pit") that meet
        `conditions` (all of them with match="all", any with "any"). Each condition is a dict:
            {"kind": "team", "field": "R", "op": ">=", "value": 20, "scope": "either"}   # a team scored 20+
            {"kind": "game", "field": "innings", "op": ">=", "value": 12}                 # 12+ innings
            {"kind": "player", "field": "HR", "op": ">=", "value": 3}                     # mode="players"
        `op` is ">=", "<=" or "="; `field` is a key from lookup_fields(); team conditions need a `scope`
        (either, both, total, winner, loser, home, away, team, opp). `team` limits the search to teams whose
        name contains it. Seasons: 2014 on in D1 baseball (no 2020), 2021 or 2022 on in the others. Not JUCO.

        Games come back one row per game (game_id, season, date, home_team, away_team, home_score, away_score,
        innings) with a column for each condition's value, named for its field and scope: `r_home` and `r_away`
        for a team's runs, `h_total` for combined hits. Player games come back one row per player game with the
        stat line as columns (pa, ab, hr, ...).
        Up to 200 rows per call; page with `offset`. attrs: total. Pro tier."""
        conditions = conditions or []
        data = self.post(f"{self._div(sport, division)}/lookup", {
            "mode": mode, "role": role, "season_from": season_from, "season_to": season_to or season_from,
            "conditions": conditions, "match": match, "team": team, "sort": sort, "desc": desc,
            "limit": limit, "offset": offset})
        rows = []
        for row in data.get("rows") or []:
            row = dict(row)
            values = row.pop("values", None) or []
            if mode == "games":
                row = {{"home": "home_team", "away": "away_team", "home_R": "home_score",
                        "away_R": "away_score"}.get(k, k): v for k, v in row.items()}
                for cond, value in zip(conditions, values):
                    name = _name(cond.get("field", "value"))
                    if isinstance(value, dict):
                        for side, v in value.items():
                            row.setdefault(f"{name}_{_name(side)}", v)
                    else:
                        scope = cond.get("scope") if cond.get("kind") == "team" else None
                        row.setdefault(f"{name}_{_name(scope)}" if scope else name, value)
            rows.append(row)
        df = _records(rows)
        if role == "bat" and "decision" in df.columns:   # a pitcher's: empty on every batting line
            df = df.drop(columns="decision")
        df.attrs = _attrs(data, "rows", "columns")
        return df

    # ------------------------------------------------------------------ tournaments

    def tournament_outlook(self, *, sport: str = "baseball", division: str = "d1") -> dict:
        """The projected national tournament field (the actual bracket once it is set): regionals (D2:
        regions) and team ratings, and bubble lists, automatic qualifiers and multi-bid conferences where the division
        has them (not NAIA). D1, D2, D3 and NAIA baseball and D1 softball. Plus tier."""
        return _frames(self.get(f"{self._div(sport, division)}/tournament/outlook"))

    def conference_tournament_probs(self, conference: str, *, locked_matchups: Optional[List[dict]] = None) -> dict:
        """D1 baseball: each team's chance (0 to 1) to reach every round of its conference tournament and win it:
        `teams` (one row per team, one column per round), `columns` (the round columns in order), `seeds`.
        `locked_matchups` fixes results already decided: [{"winner": "LSU", "loser": "Florida"}, ...]. Pro tier."""
        if locked_matchups:
            data = self.post("baseball/d1/conference-tournament/probs-with-picks",
                             {"conference": conference, "locked_matchups": locked_matchups})
        else:
            data = self.post("baseball/d1/conference-tournament/probs", {"conference": conference})
        out = {("seed_ratings" if k == "seedRatings" else k): v for k, v in data.items()}
        rounds = [_name(c) for c in out.get("columns") or []]
        teams = _records(out.get("teams"))
        for c in rounds:
            if c in teams.columns:
                teams[c] = teams[c] / 100
        out.update(columns=rounds, teams=teams)
        return out
