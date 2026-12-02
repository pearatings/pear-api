"""The `Pear` client: one method per kind of PEARatings data (baseball and softball).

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
import os
import re
import time
import warnings
from typing import Any, Dict, Iterable, List, Optional, Union
from urllib.parse import quote

import pandas as pd
import requests

from . import __version__
from .errors import (APIError, AuthenticationError, InvalidRequestError, NotFoundError, PearError,
                     RateLimitError, TierError)

DEFAULT_BASE_URL = "https://api.pearatings.com"
DIVISIONS = {"baseball": ("d1", "d2", "d3", "naia"), "softball": ("d1", "d2", "d3")}
_ERRORS = {400: InvalidRequestError, 401: AuthenticationError, 403: AuthenticationError, 404: NotFoundError,
           422: InvalidRequestError, 429: RateLimitError}
_PAGE = 200  # the API's largest page for the player leaderboard and Lookup
_MAX_WAIT = 60  # the longest the client sleeps on a rate limit: the per-minute limit resets within a minute

Date = Union[str, _dt.date]

# One name per thing. Applied to every column after it is lowercased.
_RENAME = {
    "power_rating": "rating", "tsr": "rating", "prr": "rating_rank", "tsr_rank": "rating_rank",
    "best_tsr_rank": "best_rating_rank", "avg_tsr": "avg_rating", "median_tsr": "median_rating",
    "best_team_tsr": "best_team_rating", "opponent_tsr": "opponent_rating_rank",
    "home_pr": "home_rating", "away_pr": "away_rating", "game_quality": "gqi",
    "pear": "line", "formatted_spread": "line", "is_conference_game": "conference_game",
    "home_wp": "home_win_prob", "year": "season", "team_name": "team", "data_date": "date",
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
    return _tidy(pd.json_normalize(rows), rename) if rows else pd.DataFrame()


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


def _drop_none(d: Optional[dict]) -> Optional[dict]:
    return None if d is None else {k: v for k, v in d.items() if v is not None}


def _csv(values: Union[None, str, Iterable[str]]) -> Optional[str]:
    return values if values is None or isinstance(values, str) else ",".join(values)


def _seg(text: str) -> str:
    """A team / conference / player name as one URL path segment."""
    return quote(str(text), safe="")


def _plain(name: str) -> str:
    """A team name without case, spaces or punctuation: 'Texas A&M' and 'texas a & m' are the same team."""
    return re.sub(r"[^a-z0-9]", "", str(name).casefold())


def _leaving(instead: str):
    """Marks a method that 2.0.0 removes: it still works, and warns with what to use instead."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(self, *args, **kwargs):
            warnings.warn(f"pear.{fn.__name__}() will be removed in pearatings 2.0.0. {instead}",
                          FutureWarning, stacklevel=2)
            return fn(self, *args, **kwargs)
        inner.__doc__ = f"Leaving in 2.0.0. {instead}"
        inner.leaving = instead
        return inner
    return wrap


_GAME_SPORT = {"B": "baseball", "S": "softball"}
_GAME_PARTS = ("batting", "pitching", "teams", "plays")


def _game_path(game_id: str) -> str:
    """A PEAR game id's sport/division: its prefix is the sport letter and the division number ("B1-2026-08361" =
    D1 baseball, "S2-..." = D2 softball)."""
    game_id = str(game_id)
    sport = _GAME_SPORT.get(game_id[:1])
    if sport is None or not game_id[1:2].isdigit() or game_id[2:3] != "-":
        raise ValueError(f"Not a PEAR game id: {game_id!r} (looks like 'B1-2026-08361'; see games() / team_schedule())")
    return f"{sport}/d{game_id[1]}"


def _box_tables(games: List[dict]) -> Dict[str, pd.DataFrame]:
    """Games from the box score / play-by-play endpoints stacked into tables, each row tagged with its game_id:
    `games` (one row per game: date, home_team, home_score, ...), and those of `batting`, `pitching`, `teams`
    (team lines), `plays` that the games carry."""
    out = {"games": []}
    for g in games:
        gid = g["game_id"]
        out["games"].append({k: v for k, v in g.items() if k not in _GAME_PARTS})
        for part in _GAME_PARTS:
            value = g.get(part)
            if value is None:
                continue
            rows = value if isinstance(value, list) else [r for v in value.values() for r in (v if isinstance(v, list) else [v])]
            out.setdefault(part, []).extend(dict(r, game_id=gid) for r in rows)
    return {k: _records(v) for k, v in out.items()}


class Pear:
    """PEARatings data API client.

        from pearatings import Pear
        pear = Pear()                         # key from the PEAR_API_KEY environment variable
        pear = Pear(api_key="...")            # or pass it

    Every method takes keyword-only `sport` ("baseball" | "softball", default "baseball") and `division`
    ("d1" | "d2" | "d3" | "naia", default "d1") unless it exists for one division only.
    Methods marked with a tier (Plus, Pro, Max) need that tier or higher; on a lower tier they raise TierError.
    The API address comes from `base_url`, else the PEAR_API_URL environment variable, else
    https://api.pearatings.com.

    `wait` (default True): when a call passes your tier's per-minute limit, the client sleeps until the minute
    resets (60 seconds at most) and sends it again, so a loop over teams just runs. The monthly limit is never
    waited on: that raises RateLimitError. Pass wait=False to get RateLimitError for both.
    """

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None, timeout: float = 60,
                 wait: bool = True):
        self.api_key = api_key or os.environ.get("PEAR_API_KEY")
        if not self.api_key:
            raise AuthenticationError("No API key: pass Pear(api_key=...) or set the PEAR_API_KEY environment variable")
        self.base_url = (base_url or os.environ.get("PEAR_API_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.wait = wait
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": self.api_key, "User-Agent": f"pearatings-python/{__version__}"})
        self._team_names: Dict[tuple, List[str]] = {}
        self._simulations = True   # False once the API says this key's tier has no season simulations

    def __repr__(self):
        return f"Pear(base_url={self.base_url!r})"

    # ------------------------------------------------------------------ plumbing

    def _request(self, method: str, path: str, params: Optional[dict] = None, json: Optional[dict] = None):
        for attempt in range(3):
            try:
                r = self.session.request(method, f"{self.base_url}/v1/{path}", params=_drop_none(params),
                                         json=_drop_none(json), timeout=self.timeout)
            except requests.RequestException as e:
                raise PearError(f"Could not reach {self.base_url}: {e}") from e
            if r.status_code != 429:
                break
            after = r.headers.get("Retry-After")
            after = int(after) if after and str(after).isdigit() else None
            if not self.wait or attempt == 2 or after is None or after > _MAX_WAIT:
                try:
                    detail = r.json().get("detail", r.text)
                except ValueError:
                    detail = r.text or r.reason
                raise RateLimitError(f"429: {detail}", status_code=429, retry_after=after)
            time.sleep(after + 1)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text or r.reason
            tier = r.headers.get("X-Pear-Required-Tier")
            if r.status_code == 403 and tier:
                raise TierError(f"403: {detail}", status_code=403, required_tier=tier)
            raise _ERRORS.get(r.status_code, APIError)(f"{r.status_code}: {detail}", status_code=r.status_code)
        return r

    def get(self, path: str, **params) -> Any:
        """Raw GET of any /v1 path (without the /v1/ prefix); returns the JSON as is, with the API's own names.
        Example: pear.get("baseball/d1/ratings")."""
        return self._request("GET", path, params=params).json()

    def post(self, path: str, body: Optional[dict] = None) -> Any:
        """Raw POST of any /v1 path (without the /v1/ prefix); returns the JSON as is, with the API's own names."""
        return self._request("POST", path, json=body or {}).json()

    @staticmethod
    def _div(sport: str, division: str) -> str:
        sport, division = sport.lower(), division.lower()
        if division not in DIVISIONS.get(sport, ()):
            raise ValueError(f"Unknown sport/division {sport}/{division}; choose from {DIVISIONS}")
        return f"{sport}/{division}"

    def _only(self, allowed, sport: str, division: str) -> str:
        path = self._div(sport, division)
        if path not in allowed:
            raise ValueError(f"Only available for {', '.join(allowed)}")
        return path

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

    def ratings(self, date: Optional[Date] = None, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every team's Team Strength Rating (`rating`), PCR, RQI, SOS, SOR, WAB, quadrant records, RPI (with its
        SOS and quadrants), KPI, killshots and projected record. Current by default; pass a `date` ("2027-04-18" or
        a date) for the ratings as they stood that day (current season only; Plus tier). attrs: date (of the
        ratings used). Past seasons: stats(season) for the final numbers, daily_ratings() day by day (Max tier)."""
        if isinstance(date, _dt.date):
            date = date.isoformat()
        path = f"{self._div(sport, division)}/ratings" + (f"/{_seg(date)}" if date else "")
        return _table(self.get(path), "teams")

    def preseason(self, season: int, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """A season's preseason ratings: the projection the season started from. D1 baseball has them back to
        2001; other divisions from 2026."""
        return _table(self.get(f"{self._div(sport, division)}/preseason", season=season), "teams")

    def stats(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every team's PEAR numbers for a season (default: current): rating and rating_rank, resume, killshots,
        adjusted offense / defense, and (Pro tier) starter / reliever / weekend / midweek staff values. For a
        finished season these are the end-of-season numbers.
        attrs: date, season."""
        return _table(self.get(f"{self._div(sport, division)}/stats", season=season), "stats")

    def season_totals(self, season: Optional[int] = None, *, sport: str = "baseball",
                      division: str = "d1") -> pd.DataFrame:
        """Every team's season totals, the standard box score stats (default: current; a finished season's are its
        final stats): g, ab, h, ba, tb, slg, obp, hbp, rs (runs scored), bb, ip, ra (runs allowed), er, era, whip,
        kp9 / kp7 (strikeouts per 9 / 7 innings), wp9 (walks per 9), k_bb, po, a, e, pct (fielding), and hr, 2b,
        3b, sf, sh (sacrifice bunts), so, ha, hb, pbb (hits, hit batters, walks allowed) where the source has
        them. D1 baseball goes back to 2008. PEAR's own team numbers are in stats(). attrs: date, season, count."""
        return _table(self.get(f"{self._div(sport, division)}/team-stats", season=season), "teams")

    def teams(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> List[str]:
        """Team names, in the spelling the API uses. A team name you pass that differs only by case, spaces or
        punctuation is corrected for you; an unknown one raises NotFoundError naming the closest teams."""
        return self.get(f"{self._div(sport, division)}/teams", season=season)["teams"]

    def combined_ratings(self) -> pd.DataFrame:
        """Every baseball team (D1, D2, D3, NAIA) on one rating scale: team, calibrated_rating, division."""
        return _records(self.get("baseball/combined-ratings"))

    def logo(self, team: str, *, sport: str = "baseball", division: str = "d1", variant: Optional[str] = None) -> bytes:
        """A team's logo as PNG bytes. `variant="dark"` gives the version drawn for dark backgrounds where there
        is one. Save it with open("logo.png", "wb").write(pear.logo("LSU"))."""
        where = self._div(sport, division)
        return self._for_team(lambda t: self._request("GET", f"{where}/logo/{_seg(t)}",
                                                      params={"variant": variant}).content, team, where)

    def conference_logo(self, conference: str) -> bytes:
        """A conference's logo as PNG bytes."""
        return self._request("GET", f"conference-logo/{_seg(conference)}").content

    def team_info(self, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every team this season: conference, color and alt_color (hex), city and state (D1 baseball), twitter
        (baseball) and `logo` (its API path; logo() fetches it)."""
        return _table(self.get(f"{self._div(sport, division)}/team-info"), "teams")

    def conference_ratings(self, season: Optional[int] = None, *, sport: str = "baseball",
                           division: str = "d1") -> pd.DataFrame:
        """Each conference's strength for a season (default: current; past seasons at the end), strongest first:
        teams, avg_rating, median_rating, best_team and best_team_rating, best_pcr, rank. attrs: season, date."""
        return _table(self.get(f"{self._div(sport, division)}/conference-ratings", season=season), "conferences")

    def park_factors(self, season: Optional[int] = None, *, sport: str = "baseball",
                     division: str = "d1") -> pd.DataFrame:
        """Each home park's effect by season (default: every season): `team` (the home team), `park` (runs per plate
        appearance it adds or takes away against a neutral park, from that season's play-by-play), `pa` (the plate
        appearances behind it). Not NAIA. Plus tier."""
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
              season: Optional[int] = None, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Games on a date (default: today, or the next day with games) with PEAR's `line`, home_win_prob (0 to
        1) and game quality (`gqi`); `score` once played; `neutral` for a neutral site. Filter by `team` or
        `conference`. `season` defaults to the date's year. attrs: date, count."""
        if isinstance(date, _dt.date):
            date = date.isoformat()
        if date and season is None:
            season = int(date[:4])
        df = _table(self.get(f"{self._div(sport, division)}/games", date=date, team=team, conference=conference,
                             season=season), "games")
        if "location" in df.columns:   # the API's Home / Away here says nothing: home_team and away_team do
            attrs = df.attrs
            df.insert(list(df.columns).index("location"), "neutral", df["location"] == "Neutral")
            df = df.drop(columns="location")
            df.attrs = attrs
        return df

    def schedule(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every game of a season (default: current) in one call, oldest first: game_id (not NAIA), date, time,
        home_team, away_team, neutral, scores once played, PEAR's line (`spread` as a number, `line` as text),
        home_win_prob, gqi, conference_game, hits and errors. attrs: season, count."""
        return _table(self.get(f"{self._div(sport, division)}/schedule", season=season), "games")

    def matchup(self, away: str, home: str, *, neutral: bool = False, season: Optional[int] = None,
                sport: str = "baseball", division: str = "d1") -> dict:
        """Projected line and win probabilities for any two teams: spread, line, home_win_prob and away_win_prob
        (0 to 1), gqi, home_rating, away_rating."""
        where = self._div(sport, division)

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
        for side in ("home_win_prob", "away_win_prob"):
            if isinstance(out.get(side), (int, float)):
                out[side] = round(out[side] / 100, 4)
        return out

    def team_schedule(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                      division: str = "d1") -> pd.DataFrame:
        """A team's full season, one row per game with its projection or result: date, opponent, location (home,
        away, neutral), scores, result, team_win_prob, line, gqi, the opponent's pcr and rating rank, line score,
        game_id. attrs: team, date (of the data)."""
        where = self._div(sport, division)
        df = self._for_team(lambda t: _table(self.post(f"{where}/team-schedule", {"team_name": t, "season": season}),
                                             "schedule"), team, where, season, empty=lambda df: df.empty)
        if "location" in df.columns:
            df["location"] = df["location"].str.lower()
        return df

    def team_game_log(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                      division: str = "d1") -> pd.DataFrame:
        """A team's season game by game (default: current): opponent, location, result, team_score, opp_score,
        pregame win_prob, PEAR's line, gqi, and from play-by-play xr, opp_xr, win_exp (postgame win expectancy)
        and excitement. attrs: team, season. Pro tier."""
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

    def players(self, season: Optional[int] = None, *, side: str = "hitting", sort: Optional[str] = None,
                order: Optional[str] = None, conferences: Union[None, str, Iterable[str]] = None,
                positions: Union[None, str, Iterable[str]] = None, search: Optional[str] = None,
                limit: Optional[int] = 200, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Player leaderboard for a season (default: the newest season with player stats): `side` "hitting" or
        "pitching", sorted by `sort` (a stat column, any case: "hr", "p_era"; default prv) in `order` ("asc" |
        "desc"). Filters: `conferences`, `positions` (hitting: C, IF, OF, UT, DH), `search` (player or team name).
        Returns the top `limit` players (default 200, one API call); limit=None fetches every matching player,
        200 per call. attrs: total, season. Plus tier."""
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

    def roster(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
               division: str = "d1") -> pd.DataFrame:
        """A team's players for a season with their season stats (hitting, pitching `p_*`, fielding `f_*`) and
        roster details. Before a season starts: next season's roster with each player's status.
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

    def returning(self, season: Optional[int] = None) -> pd.DataFrame:
        """D1 baseball: each team's returning production for the coming season (default: current), from its
        roster: player counts by status, last season's hitting / pitching runs above average of the players it has
        (hit_raa, pitch_raa; _ret returners, _tr transfers), the share of at-bats / innings returning (ret_ab,
        ret_ip) or added (added_ab, added_ip), and ranks. attrs: season. Plus tier."""
        return _table(self.get("baseball/d1/returning", season=season), "teams")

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
            out["games"] = games.drop(columns=[c for c in ("batting", "pitching") if c in games and games[c].isna().all()])
        return {("player" if k == "name" else k): v for k, v in out.items()}

    # ------------------------------------------------------------------ box scores and play-by-play

    def box_score(self, game_id: str) -> dict:
        """One game's box score by PEAR game id (the `game_id` column of games() / schedule() / team_schedule()):
        `game` (a nested dict: date, neutral, home and away with team, score, hits, errors, innings, and expected
        runs) and DataFrames `batting`, `pitching` (both teams; `side` says which) and `teams` (team lines). Sport
        and division come from the id. Pro tier."""
        return self._game(game_id, "box-score")

    def play_by_play(self, game_id: str) -> pd.DataFrame:
        """One game's plays, in order: the play, batter, pitcher, base-out state before and after, home_win_prob
        after it. attrs: the game (date, home, away, pregame win probability, Excitement Index).
        Pro tier."""
        data = self.get(f"{_game_path(game_id)}/play-by-play/{_seg(game_id)}")
        return _table(data, "plays")

    def game(self, game_id: str) -> dict:
        """One game, everything: box_score() plus `plays` (play_by_play()). Pro tier."""
        return self._game(game_id, "game")

    def _game(self, game_id: str, endpoint: str) -> dict:
        data = self.get(f"{_game_path(game_id)}/{endpoint}/{_seg(game_id)}")
        tables = _box_tables([data])
        tables.pop("games")
        return {"game": _keys({k: v for k, v in data.items() if k not in _GAME_PARTS}), **tables}

    def team_box_scores(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                        division: str = "d1") -> Dict[str, pd.DataFrame]:
        """Every box score of a team's season (default: current) in one call, stacked into DataFrames tagged with
        `game_id`: `games` (one row per game: home_team, home_score, ...), `batting`, `pitching`, `teams` (team
        lines). Pro tier."""
        return self._team_games(team, season, "box-scores", sport, division)

    def team_play_by_play(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                          division: str = "d1") -> pd.DataFrame:
        """Every play of a team's season (default: current) in one call, one row per play tagged with `game_id`.
        attrs: team, season, games (one record per game: date, teams, score). Pro tier."""
        tables = self._team_games(team, season, "play-by-play", sport, division)
        plays = tables.get("plays", pd.DataFrame())
        plays.attrs = {"team": tables["games"].attrs.get("team"), "season": tables["games"].attrs.get("season"),
                       "games": tables["games"].to_dict("records")}
        return plays

    def team_games(self, team: str, season: Optional[int] = None, *, sport: str = "baseball",
                   division: str = "d1") -> Dict[str, pd.DataFrame]:
        """team_box_scores() plus `plays`: every game of a team's season, everything, in one call. Pro tier."""
        return self._team_games(team, season, "games", sport, division)

    def run_expectancy(self, season: Optional[int] = None, *, sport: str = "baseball",
                       division: str = "d1") -> pd.DataFrame:
        """A season's run expectancy matrix (default: newest): bases ("100" = runner on first), outs, re (expected
        runs to the end of the inning), plays. Not NAIA. attrs: season. Pro tier."""
        return _table(self.get(f"{self._div(sport, division)}/run-expectancy", season=season), "matrix")

    def _team_games(self, team, season, endpoint, sport, division) -> Dict[str, pd.DataFrame]:
        where = self._div(sport, division)

        def call(t):
            data = self.get(f"{where}/team/{_seg(t)}/{endpoint}" + (f"/{int(season)}" if season else ""))
            tables = _box_tables(data["games"])
            tables["games"].attrs = {"team": data["team"], "season": data["season"]}
            return tables
        return self._for_team(call, team, where, season)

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
        """Past national tournament results by season (not NAIA): season, champion, runner_up, teams, mop."""
        return _table(self.get(f"{self._div(sport, division)}/tournament-history"), "years")

    def daily_ratings(self, date: Date) -> pd.DataFrame:
        """D1 baseball: every team's `rating`, rqi and `resume_quality`, sos, remsos, pcr and `pcr_score` as they
        stood on `date`, any day of a finished season since 2016 (no 2020), on the current rating (rqi, sos,
        remsos, pcr are ranks). A day counts every game before it; a day after no games gives the newest earlier
        day. attrs: date (of the numbers used), season. Max tier."""
        if isinstance(date, _dt.date):
            date = date.isoformat()
        return _table(self.get(f"baseball/d1/daily-ratings/{_seg(date)}"), "teams")

    def team_daily_ratings(self, team: str, season: int) -> pd.DataFrame:
        """D1 baseball: one team's finished season day by day, oldest first, with daily_ratings()'s columns and
        `date`. attrs: team, season. Max tier."""
        return self._for_team(
            lambda t: _table(self.get(f"baseball/d1/team/{_seg(t)}/daily-ratings", season=season), "days"),
            team, "baseball/d1", season)

    # ------------------------------------------------------------------ lookup

    def lookup_fields(self, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        """Every Lookup field in one table: kind (game | team | bat | pit), key (what a condition's `field`
        takes, exactly as spelled), label, group, unit. Pro tier."""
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
        name contains it. Seasons: 2014 on in D1 baseball, no 2020.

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
        df.attrs = _attrs(data, "rows", "columns")
        return df

    # ------------------------------------------------------------------ tournaments

    def tournament_outlook(self, *, sport: str = "baseball", division: str = "d1") -> dict:
        """The projected national tournament field (the actual bracket once it is set): regionals (D2:
        regions), bubble lists, automatic qualifiers, multi-bid conferences, team ratings. Plus tier."""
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

    # ------------------------------------------------------------------ leaving in 2.0.0
    # Each of these still works and warns. What to use instead is in the warning and in help().

    @_leaving("Use season_totals(): the same table under the name that says what it is.")
    def team_stats(self, season: Optional[int] = None, *, sport: str = "baseball",
                   division: str = "d1") -> pd.DataFrame:
        return self.season_totals(season, sport=sport, division=division)

    @_leaving("Use ratings() or stats(season) with team_schedule(team): the same numbers and games.")
    def team(self, team: str, *, sport: str = "baseball", division: str = "d1") -> dict:
        return _frames(self.get(f"{self._div(sport, division)}/team/{_seg(team)}"))

    @_leaving('Use the conference column of ratings() or stats(season): dict(zip(df["team"], df["conference"])).')
    def team_conferences(self, season: Optional[int] = None, *, sport: str = "baseball",
                         division: str = "d1") -> Dict[str, str]:
        return self.get(f"{self._div(sport, division)}/team-conferences", season=season)["team_conferences"]

    @_leaving('Use conference_ratings(season)["conference"], or the conference column of ratings().')
    def conferences(self, season: Optional[int] = None, *, sport: str = "baseball", division: str = "d1") -> List[str]:
        return self.get(f"{self._div(sport, division)}/conferences", season=season)["conferences"]

    @_leaving('Use ratings() and keep one conference: df[df["conference"] == "SEC"].')
    def conference_standings(self, conference: str, *, division: str = "d1") -> pd.DataFrame:
        return _table(self.get(f"{self._div('baseball', division)}/conference/{_seg(conference)}"), "teams")

    @_leaving("Use stats() for wins, losses and pcr, or projections() for conference records.")
    def records(self, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        records = self.get(f"{self._div(sport, division)}/current-records")["records"]
        return _tidy(pd.DataFrame.from_dict(records, orient="index").rename_axis("team").reset_index())

    @_leaving('Use the pcr column of ratings(): dict(zip(df["team"], df["pcr"])).')
    def pcr_ranks(self, *, sport: str = "baseball", division: str = "d1") -> Dict[str, int]:
        return self.get(f"{self._div(sport, division)}/team-pcrs")["team_pcrs"]

    @_leaving("Use the twitter column of team_info().")
    def twitter(self, *, division: str = "d1") -> pd.DataFrame:
        return _table(self.get(f"{self._div('baseball', division)}/twitter"), "teams")

    @_leaving("Use the city and state columns of team_info().")
    def cities(self) -> pd.DataFrame:
        return _table(self.get("baseball/d1/cities"), "teams")

    @_leaving("Use coaches(): each coach's row has the head coaching totals and a tenures list.")
    def coach_tenures(self, coach_id: Optional[str] = None, *, team: Optional[str] = None) -> pd.DataFrame:
        return _table(self.get("baseball/d1/coach-tenures", coach_id=coach_id, team=team), "tenures")

    @_leaving("Use projections(): the same table plus, on the Pro tier, the season simulation.")
    def conference_projections(self, *, sport: str = "baseball", division: str = "d1") -> pd.DataFrame:
        return self.projections(sport=sport, division=division)

    @_leaving("Use projections(): one row per team with the simulation's columns joined on.")
    def season_projection(self, *, sport: str = "baseball", division: str = "d1") -> dict:
        return _frames(self.get(f"{self._div(sport, division)}/season-projection"))

    @_leaving("Use history() with no team.")
    def historical_table(self) -> pd.DataFrame:
        return self.history()

    @_leaving("Use lookup_fields(); the seasons and scopes are listed in help(pear.lookup).")
    def lookup_options(self, *, sport: str = "baseball", division: str = "d1") -> dict:
        return _frames(self.get(f"{self._div(sport, division)}/lookup-options"))

    @_leaving("The games are in schedule() and games(); the field is in tournament_outlook().")
    def tournament_regionals(self, season: Optional[int] = None) -> dict:
        return _frames(self.get("baseball/d1/tournament/regionals", season=season))

    @_leaving("A team's numbers are in ratings() and stats(); the field is in tournament_outlook().")
    def tournament_team(self, team: str, *, sport: str = "baseball", division: str = "d1") -> dict:
        path = self._only(("baseball/d1", "softball/d1", "baseball/d3"), sport, division)
        return self.get(f"{path}/tournament/team", team=team)

    @_leaving("Bracket simulations are leaving the client; the projected field stays in tournament_outlook().")
    def simulate_bracket(self, outlook: Optional[dict] = None, *, seed: Optional[int] = None,
                         sport: str = "baseball", division: str = "d1") -> dict:
        path = self._only(("baseball/d1", "softball/d1", "baseball/d3", "baseball/d2"), sport, division)
        if path == "baseball/d2":
            body = {"seed": seed}
        else:
            outlook = outlook or self.get(f"{path}/tournament/outlook")
            regionals = outlook["regionals"]
            if isinstance(regionals, pd.DataFrame):
                regionals = regionals.to_dict("records")
            body = {"regionals": regionals, "ratings": outlook["ratings"], "seed": seed}
        return _frames(self.post(f"{path}/tournament/simulate-bracket", body))

    @_leaving("Bracket simulations are leaving the client; the projected field stays in tournament_outlook().")
    def d2_simulate_cary(self, teams: List[str], *, seed: Optional[int] = None) -> dict:
        return _frames(self.post("baseball/d2/tournament/simulate-cary", {"teams": teams, "seed": seed}))

    @_leaving("Bracket simulations are leaving the client; the projected field stays in tournament_outlook().")
    def naia_simulate_regional(self, seeds: List[str], *, format: str = "5team", seed: Optional[int] = None) -> dict:
        return _frames(self.post("baseball/naia/tournament/simulate-regional",
                                 {"seeds": seeds, "format": format, "seed": seed}))

    @_leaving("Bracket simulations are leaving the client; the projected field stays in tournament_outlook().")
    def naia_simulate_ws(self, teams: Optional[List[str]] = None, *, regional_picks: Optional[dict] = None,
                         seed: Optional[int] = None, n: Optional[int] = None) -> dict:
        return _frames(self.post("baseball/naia/tournament/simulate-ws",
                                 {"regional_picks": regional_picks or {}, "seed": seed, "n": n}))

    @_leaving("Bracket simulations are leaving the client; the projected field stays in tournament_outlook().")
    def naia_ws_odds(self, teams: List[str]) -> dict:
        return _frames(self.post("baseball/naia/tournament/ws-champion-odds", {"teams": teams}))
