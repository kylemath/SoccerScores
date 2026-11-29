"""Pull public U15 Boys schedules and standings from the EMSA portal."""

from __future__ import annotations

import html
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from urllib.parse import unquote

import requests

PORTAL = "https://portal.emsamain.com"
SCHEDULES_PAGE = f"{PORTAL}/schedules"
SOURCE_PAGE = "https://emsamain.com/schedules/"

# Community divisions stay in the portal data, but the dashboard only loads club tiers.
INCLUDE_COMMUNITY = False

FORFEIT_LABELS = {
    "approved": "Final",
    "pending_approval": "Pending",
    "approved_forfeit": "Forfeit",
    "approved_default": "Default",
    "approved_double_forfeit": "Double forfeit",
}

_thread_local = threading.local()


def _natural_key(value: str):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value or "")]


def _session() -> requests.Session:
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": "SoccerScores/1.0 (U15 Boys dashboard)",
                "Accept": "application/json",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": SCHEDULES_PAGE,
            }
        )
        response = session.get(SCHEDULES_PAGE, timeout=40)
        response.raise_for_status()
        token = session.cookies.get("XSRF-TOKEN")
        if token:
            session.headers["X-XSRF-TOKEN"] = unquote(token)
        _thread_local.session = session
    return session


def _request(method: str, url: str, **kwargs):
    last_error = None
    for attempt in range(5):
        session = _session()
        try:
            response = session.request(method, url, timeout=40, **kwargs)
        except requests.RequestException as exc:
            last_error = exc
            _thread_local.session = None
            time.sleep(1.5 * (attempt + 1))
            continue
        if response.status_code in (419, 401) and attempt < 4:
            _thread_local.session = None
            last_error = requests.HTTPError(f"{response.status_code} from {url}")
            continue
        if response.status_code == 429 and attempt < 4:
            last_error = requests.HTTPError(f"429 from {url}")
            time.sleep(1.5 * (attempt + 1))
            continue
        response.raise_for_status()
        return response.json()
    raise last_error or RuntimeError(f"Request failed: {url}")


def _page_state() -> dict:
    response = _session().get(SCHEDULES_PAGE, timeout=40, headers={"Accept": "text/html"})
    response.raise_for_status()
    match = re.search(r'id="app" data-page="([^"]+)"', response.text)
    if not match:
        raise RuntimeError("EMSA schedule page did not include schedule data.")
    return json.loads(html.unescape(match.group(1)))


def _is_u15_boys(division: dict) -> bool:
    name = (division.get("name") or "").lower()
    return "u15" in name and "boy" in name and "girl" not in name and division.get("gender") == "Male"


def discover_targets() -> list[dict]:
    page = _page_state()
    vuex = json.loads(page["props"]["$vuex"])
    state = vuex["modules"]["app"]["modules"]["options"]["state"]

    active_masters = {season["id"] for season in state["allMasterSeasons"] if season.get("is_active")}
    seasons = {
        season["id"]: season
        for season in state["allScheduleSeasons"]
        if season.get("publish_schedules") and season.get("master_season_id") in active_masters
    }
    divisions = [
        division
        for division in state["allDivisions"]
        if division.get("season_id") in seasons
        and _is_u15_boys(division)
        and division.get("is_active", True)
        and (INCLUDE_COMMUNITY or division.get("is_club_division"))
    ]
    rounds_by_division: dict[int, list] = {}
    for game_round in state["allRounds"]:
        if game_round.get("schedule_visibility") and game_round.get("is_active", True):
            rounds_by_division.setdefault(game_round["division_id"], []).append(game_round)

    targets = []
    for division in divisions:
        season = seasons[division["season_id"]]
        for game_round in rounds_by_division.get(division["id"], []):
            payload = _request("POST", f"{PORTAL}/api/v1/schedule/tiers", json={"round": game_round["id"]})
            tiers = payload["$vuex"]["modules"]["app"]["modules"]["options"]["state"].get("allTiers") or []
            targets.append(
                {
                    "season_id": season["id"],
                    "season_name": season["name"],
                    "division_id": division["id"],
                    "division_name": division["name"],
                    "is_club": bool(division.get("is_club_division")),
                    "show_scores": bool(division.get("show_scores", True)),
                    "show_standing": bool(division.get("show_standing", True)),
                    "round_id": game_round["id"],
                    "round_name": game_round["name"],
                    "tiers": [
                        {"id": tier["id"], "name": tier["name"], "team_count": len(tier.get("teams") or [])}
                        for tier in tiers
                        if tier.get("is_active", True)
                    ],
                }
            )
    targets.sort(key=lambda item: (not item["is_club"], _natural_key(item["division_name"]), _natural_key(item["round_name"])))
    for target in targets:
        target["tiers"].sort(key=lambda tier: _natural_key(tier["name"]))
    return targets


def _schedule_page(season_id: int, division_id: int, round_id: int, tier_id: int, page: int) -> dict:
    payload = _request(
        "GET",
        f"{PORTAL}/api/v1/schedule",
        params={
            "page": page,
            "season": season_id,
            "division": division_id,
            "round": round_id,
            "tier": tier_id,
        },
    )
    modules = payload.get("$vuex", {}).get("modules", {})
    listing = modules.get("schedule", {}).get("state", {}).get("all", {})
    standings = modules.get("tier", {}).get("state", {}).get("standings") or []
    return {
        "games": listing.get("data") or [],
        "last_page": listing.get("last_page") or 1,
        "standings": standings,
    }


def _team(team: dict | None) -> dict | None:
    if not team:
        return None
    colour_a = team.get("colour_a")
    colour_b = team.get("colour_b")
    return {
        "name": team.get("name") or "TBD",
        "colour_a": colour_a.get("value") if isinstance(colour_a, dict) else colour_a,
        "colour_b": colour_b.get("value") if isinstance(colour_b, dict) else colour_b,
    }


def _score(game: dict, show_scores: bool) -> dict | None:
    if not show_scores:
        return None
    sheet = game.get("sheet") or {}
    logs = sheet.get("sheet_score_logs_count") or 0
    status = (sheet.get("status") or {}).get("name")
    if logs <= 0:
        return None
    return {
        "home": sheet.get("home_score"),
        "away": sheet.get("away_score"),
        "label": FORFEIT_LABELS.get(status, (sheet.get("status") or {}).get("label") or "Score"),
        "status": status,
    }


def _venue(game: dict) -> str | None:
    availability = game.get("availability") or {}
    place = availability.get("label") or availability.get("field_name")
    field = availability.get("field_number")
    if place and field and field not in place:
        return f"{place} · {field}"
    return place or field


def _game_row(game: dict, show_scores: bool) -> dict:
    status = game.get("status") or {}
    return {
        "id": game.get("id"),
        "date": game.get("date"),
        "time": (game.get("time") or "")[:5],
        "home": _team(game.get("home_team")),
        "away": _team(game.get("away_team")),
        "score": _score(game, show_scores),
        "exhibition": bool(game.get("is_exhibit")),
        "ended": bool(game.get("is_ended")),
        "status": status.get("name"),
        "status_label": status.get("label"),
        "venue": _venue(game),
    }


def _league_results(games: list[dict]) -> list[dict]:
    """Scored league games. Exhibition results are shown on the board but do not break ties."""
    results = []
    for game in games:
        if game.get("exhibition") or not game.get("score"):
            continue
        home = (game.get("home") or {}).get("name")
        away = (game.get("away") or {}).get("name")
        if not home or not away:
            continue
        results.append(
            {
                "home": home,
                "away": away,
                "home_goals": game["score"].get("home") or 0,
                "away_goals": game["score"].get("away") or 0,
                "double_forfeit": game["score"].get("status") == "approved_double_forfeit",
            }
        )
    return results


def _head_to_head(name_a: str, name_b: str, results: list[dict]) -> tuple[dict, dict]:
    """Points, then goal difference, from league games played between these two teams."""
    points = {name_a: 0, name_b: 0}
    differential = {name_a: 0, name_b: 0}
    for result in results:
        sides = {result["home"], result["away"]}
        if sides != {name_a, name_b} or result["double_forfeit"]:
            continue
        home_goals = result["home_goals"]
        away_goals = result["away_goals"]
        differential[result["home"]] += home_goals - away_goals
        differential[result["away"]] += away_goals - home_goals
        if home_goals > away_goals:
            points[result["home"]] += 3
        elif home_goals < away_goals:
            points[result["away"]] += 3
        else:
            points[result["home"]] += 1
            points[result["away"]] += 1
    return points, differential


def _two_team_order(teams: list[dict], results: list[dict]) -> list[dict]:
    """Section 5.23 two-team tie: head-to-head points, head-to-head goal difference, fewest goals against, overall goal difference."""
    first, second = teams
    points, differential = _head_to_head(first["team"], second["team"], results)

    def ahead(left: dict, right: dict) -> bool:
        if points[left["team"]] != points[right["team"]]:
            return points[left["team"]] > points[right["team"]]
        if differential[left["team"]] != differential[right["team"]]:
            return differential[left["team"]] > differential[right["team"]]
        if left["ga"] != right["ga"]:
            return left["ga"] < right["ga"]
        if left["gd"] != right["gd"]:
            return left["gd"] > right["gd"]
        return (left["team"] or "").lower() < (right["team"] or "").lower()

    return [first, second] if ahead(first, second) else [second, first]


def _break_points_tie(teams: list[dict], results: list[dict]) -> list[dict]:
    """Order teams that are level on points.

    Three or more teams skip head-to-head and use fewest goals against, then overall
    goal difference. When a step leaves exactly two teams, those two start over at
    head-to-head. Penalty kicks are not available from the schedule, so a deadlock
    stays in team-name order.
    """
    if len(teams) <= 1:
        return list(teams)
    if len(teams) == 2:
        return _two_team_order(teams, results)
    return _separate(teams, results, key="ga", lower_better=True, then_goal_diff=True)


def _separate(teams: list[dict], results: list[dict], key: str, lower_better: bool, then_goal_diff: bool) -> list[dict]:
    ordered_keys = sorted({team[key] for team in teams}, reverse=not lower_better)
    buckets = []
    for value in ordered_keys:
        buckets.append([team for team in teams if team[key] == value])
    if len(buckets) == 1:
        if then_goal_diff:
            return _separate(teams, results, key="gd", lower_better=False, then_goal_diff=False)
        return sorted(teams, key=lambda team: (team["team"] or "").lower())

    ranked = []
    for bucket in buckets:
        if len(bucket) == 1:
            ranked.extend(bucket)
        elif len(bucket) == 2:
            ranked.extend(_two_team_order(bucket, results))
        elif then_goal_diff:
            ranked.extend(_separate(bucket, results, key="gd", lower_better=False, then_goal_diff=False))
        else:
            ranked.extend(sorted(bucket, key=lambda team: (team["team"] or "").lower()))
    return ranked


def _sorted_standings(rows: list, games: list[dict] | None = None) -> list[dict]:
    standings = [_standing_row(row) for row in rows]
    results = _league_results(games or [])
    by_points: list[list[dict]] = []
    for row in sorted(standings, key=lambda item: -item["pts"]):
        if by_points and by_points[-1][0]["pts"] == row["pts"]:
            by_points[-1].append(row)
        else:
            by_points.append([row])
    ordered = []
    for group in by_points:
        ordered.extend(_break_points_tie(group, results))
    return ordered


def _standing_row(row: dict) -> dict:
    return {
        "team_id": row.get("team_id"),
        "team": row.get("team_name"),
        "colour_a": row.get("colour_a"),
        "colour_b": row.get("colour_b"),
        "gp": row.get("games_played") or 0,
        "w": row.get("wins") or 0,
        "t": row.get("ties") or 0,
        "l": row.get("losses") or 0,
        "gf": row.get("goals_for") or 0,
        "ga": row.get("goals_against") or 0,
        "gd": row.get("goal_diff") or 0,
        "pts": row.get("points") or 0,
        "ppg": row.get("points_per_game") or 0,
    }


def _team_names(game: dict) -> list[str]:
    names = []
    for side in (game.get("home"), game.get("away")):
        name = (side or {}).get("name")
        if name:
            names.append(name)
    return names


def _upcoming_week(rows: list[dict], today: datetime | None = None) -> list[dict]:
    """Unplayed games in the next Monday–Sunday week.

    A week with no games falls through to the following week that has some.
    Games still to be played today are included with the immediate next week.
    A team with a bye that week still gets its next game.
    """
    today_date = (today or datetime.now()).date()
    pending = []
    for game in sorted(rows, key=lambda game: (game["date"] or "", game["time"] or "")):
        if game["score"] or game["ended"] or not game["date"]:
            continue
        try:
            played = datetime.strptime(game["date"], "%Y-%m-%d").date()
        except ValueError:
            continue
        if played >= today_date:
            pending.append((played, game))
    if not pending:
        return []

    if today_date.weekday() == 6:
        monday = today_date + timedelta(days=1)
    else:
        monday = today_date - timedelta(days=today_date.weekday())

    chosen = []
    for _ in range(20):
        sunday = monday + timedelta(days=6)
        if today_date.weekday() == 6 and monday == today_date + timedelta(days=1):
            chosen = [game for played, game in pending if played == today_date or monday <= played <= sunday]
        else:
            chosen = [game for played, game in pending if monday <= played <= sunday]
        if chosen:
            break
        monday = sunday + timedelta(days=1)
    if not chosen:
        return []

    covered = set()
    seen = set()
    for game in chosen:
        seen.add(game.get("id"))
        covered.update(_team_names(game))
    extras = []
    for _played, game in pending:
        if game.get("id") in seen:
            continue
        names = _team_names(game)
        if any(name not in covered for name in names):
            extras.append(game)
            seen.add(game.get("id"))
            covered.update(names)
    return sorted(chosen + extras, key=lambda game: (game["date"] or "", game["time"] or ""))


def _assemble_tier(target: dict, tier: dict, pages: dict[int, dict]) -> dict:
    show_scores = target["show_scores"]
    first = pages.get(1) or {"games": [], "standings": []}
    games = []
    for page in sorted(pages):
        games.extend(pages[page]["games"])

    seen = set()
    rows = []
    for game in games:
        if game.get("id") in seen:
            continue
        seen.add(game.get("id"))
        rows.append(_game_row(game, show_scores))
    rows.sort(key=lambda game: (game["date"] or "", game["time"] or ""), reverse=True)

    recent = [game for game in rows if game["score"]][:8]
    upcoming = _upcoming_week(rows)
    fixtures = []
    for game in rows:
        home = (game.get("home") or {}).get("name")
        away = (game.get("away") or {}).get("name")
        if not home or not away:
            continue
        score = game.get("score") or {}
        fixtures.append(
            {
                "home": home,
                "away": away,
                "home_goals": score.get("home"),
                "away_goals": score.get("away"),
                "played": bool(game.get("score")),
                "exhibition": bool(game.get("exhibition")),
                "status": score.get("status"),
            }
        )

    return {
        "id": tier["id"],
        "name": tier["name"],
        "team_count": tier["team_count"],
        "standings": _sorted_standings(first["standings"], rows) if target["show_standing"] else [],
        "recent_games": recent,
        "upcoming": upcoming,
        "fixtures": fixtures,
        "games_scheduled": len(rows),
        "games_scored": sum(1 for game in rows if game["score"]),
    }


def load_u15_board() -> dict:
    targets = discover_targets()
    tier_count = sum(len(target["tiers"]) for target in targets)
    print(f"Loading {tier_count} U15 Boys tiers across {len(targets)} divisions", flush=True)
    errors = []
    page_one: dict[tuple, dict] = {}

    def fetch_keyed(target: dict, tier: dict, page: int):
        key = (target["division_id"], target["round_id"], tier["id"])
        result = _schedule_page(target["season_id"], target["division_id"], target["round_id"], tier["id"], page)
        return key, page, result

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(fetch_keyed, target, tier, 1)
            for target in targets
            for tier in target["tiers"]
        ]
        for future in as_completed(futures):
            try:
                key, page, result = future.result()
            except Exception as exc:
                errors.append(str(exc))
                continue
            page_one.setdefault(key, {})[page] = result

        more = []
        for target in targets:
            for tier in target["tiers"]:
                key = (target["division_id"], target["round_id"], tier["id"])
                first = (page_one.get(key) or {}).get(1)
                if not first:
                    continue
                last_page = min(first["last_page"], 60)
                for page in range(2, last_page + 1):
                    more.append(pool.submit(fetch_keyed, target, tier, page))
        for future in as_completed(more):
            try:
                key, page, result = future.result()
            except Exception as exc:
                errors.append(str(exc))
                continue
            page_one.setdefault(key, {})[page] = result

    divisions = []
    for target in targets:
        tiers = []
        for tier in target["tiers"]:
            key = (target["division_id"], target["round_id"], tier["id"])
            pages = page_one.get(key)
            if not pages:
                errors.append(f"No schedule returned for {target['division_name']} {tier['name']}")
                continue
            tiers.append(_assemble_tier(target, tier, pages))
        divisions.append(
            {
                "season": target["season_name"],
                "name": target["division_name"],
                "round": target["round_name"],
                "is_club": target["is_club"],
                "tiers": tiers,
            }
        )

    return {
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": SOURCE_PAGE,
        "divisions": divisions,
        "errors": errors,
    }


if __name__ == "__main__":
    board = load_u15_board()
    for division in board["divisions"]:
        print(f"\n{division['name']} · {division['season']} · {division['round']}")
        for tier in division["tiers"]:
            print(
                f"  {tier['name']}: {len(tier['standings'])} teams, "
                f"{tier['games_scored']} scored / {tier['games_scheduled']} scheduled"
            )
    if board["errors"]:
        print("ERRORS", board["errors"])
