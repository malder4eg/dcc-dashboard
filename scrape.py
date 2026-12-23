#!/usr/bin/env python3
"""Download private ESPN DCC matchup totals and write data.json.

Authentication is supplied only through ESPN_S2 and ESPN_SWID environment
variables. Secrets are never written to disk or included in output.

data.json is rewritten only when ESPN data actually changes. This prevents
unnecessary commits and GitHub Pages deployments when an hourly check finds
no new statistics.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests


LEAGUE_ID = 1798821806
SEASON_ID = 2027

ROOT = Path(__file__).resolve().parent

API = (
    "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fhl/"
    f"seasons/{SEASON_ID}/segments/0/leagues/{LEAGUE_ID}"
)


CATEGORIES = [
    {"key": "G", "label": "G", "stat": "13", "lower": False, "format": "int"},
    {"key": "A", "label": "A", "stat": "14", "lower": False, "format": "int"},
    {"key": "PTS", "label": "PTS", "stat": "16", "lower": False, "format": "int"},
    {"key": "+/-", "label": "+/-", "stat": "15", "lower": False, "format": "int"},
    {"key": "PPP", "label": "PPP", "stat": "38", "lower": False, "format": "int"},
    {"key": "SHP", "label": "SHP", "stat": "39", "lower": False, "format": "int"},
    {"key": "FOW", "label": "FOW", "stat": "23", "lower": False, "format": "int"},
    {"key": "TOI", "label": "TOI", "stat": "26", "lower": False, "format": "time"},
    {"key": "SOG", "label": "SOG", "stat": "29", "lower": False, "format": "int"},
    {"key": "HIT", "label": "HIT", "stat": "31", "lower": False, "format": "int"},
    {"key": "BLK", "label": "BLK", "stat": "32", "lower": False, "format": "int"},
    {"key": "W", "label": "W", "stat": "1", "lower": False, "format": "int"},
    {"key": "SV", "label": "SV", "stat": "6", "lower": False, "format": "int"},
    {"key": "SO", "label": "SO", "stat": "7", "lower": False, "format": "int"},
    {"key": "GAA", "label": "GAA", "stat": "10", "lower": True, "format": "ratio2"},
    {"key": "SV%", "label": "SV%", "stat": "11", "lower": False, "format": "ratio3"},
]


REAL_DATA_KEYS = {
    "G",
    "A",
    "PTS",
    "PPP",
    "SHP",
    "FOW",
    "TOI",
    "SOG",
    "HIT",
    "BLK",
    "W",
    "SV",
    "SO",
}


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()

    if not value:
        raise RuntimeError(
            f"Не задан обязательный секрет {name}"
        )

    return value


def session() -> requests.Session:
    client = requests.Session()

    client.headers.update(
        {
            "User-Agent": "DCCCategoryDashboard/1.0",
        }
    )

    client.cookies.update(
        {
            "espn_s2": required_env("ESPN_S2"),
            "SWID": required_env("ESPN_SWID"),
        }
    )

    return client


def get_json(
    client: requests.Session,
    *,
    params: list[tuple[str, str]],
    headers: dict | None = None,
    url: str | None = None,
) -> dict:

    response = client.get(
        url or API,
        params=params,
        headers=headers or {},
        timeout=45,
    )

    if response.status_code == 401:
        raise RuntimeError(
            "ESPN отклонил авторизацию. "
            "Обновите ESPN_S2 и ESPN_SWID."
        )

    response.raise_for_status()

    payload = response.json()

    return payload[0] if isinstance(payload, list) else payload


def team_name(team: dict) -> str:
    if team.get("name"):
        return team["name"]

    full = " ".join(
        x
        for x in (
            team.get("location"),
            team.get("nickname"),
        )
        if x
    )

    return (
        full.strip()
        or team.get("abbrev")
        or f"Team {team['id']}"
    )


def matchup_periods(settings: dict) -> dict[int, list[int]]:
    raw = (
        settings
        .get("scheduleSettings", {})
        .get("matchupPeriods", {})
    )

    return {
        int(key): [int(x) for x in value]
        for key, value in raw.items()
    }


def side_stats(
    side: dict,
) -> tuple[
    dict[str, float | None],
    dict[str, float | None],
    bool,
]:

    cumulative = side.get("cumulativeScore") or {}
    score_by_stat = cumulative.get("scoreByStat") or {}

    stats: dict[str, float | None] = {}
    raw: dict[str, float | None] = {}

    for stat_id, item in score_by_stat.items():
        raw[str(stat_id)] = item.get("score")

    for cat in CATEGORIES:
        stats[cat["key"]] = raw.get(cat["stat"])

    ineligible = any(
        bool(
            (score_by_stat.get(cat["stat"]) or {})
            .get("ineligible")
        )
        for cat in CATEGORIES
        if cat["key"] in {"GAA", "SV%"}
    )

    return stats, raw, ineligible


def fetch_week(
    client: requests.Session,
    week: int,
    scoring_period: int | None,
    names: dict[int, str],
    views: tuple[str, ...] = ("mMatchupScore", "mScoreboard"),
    use_filter: bool = True,
    endpoint: str | None = None,
    probe: bool = False,
) -> dict:

    fantasy_filter = {
        "schedule": {
            "filterMatchupPeriodIds": {
                "value": [week]
            }
        }
    }

    data = get_json(
        client,
        params=[
            *[("view", view) for view in views],
            ("matchupPeriodId", str(week)),
            *([("scoringPeriodId", str(scoring_period))] if scoring_period is not None else []),
        ],
        headers={
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            **({"x-fantasy-filter": json.dumps(fantasy_filter)} if use_filter else {})
        },
        url=endpoint,
    )

    teams: dict[int, dict] = {}
    pairs: list[list[str]] = []

    for matchup in data.get("schedule", []):
        if int(
            matchup.get("matchupPeriodId", 0)
        ) != week:
            continue

        pair: list[str] = []

        for side_key in ("home", "away"):
            side = matchup.get(side_key) or {}
            team_id = side.get("teamId")

            if not team_id:
                continue

            team_id = int(team_id)

            if team_id not in names:
                continue

            stats, raw, ineligible = side_stats(side)
            if probe and team_id == 12:
                print(f"ESPN probe team 12: side keys={sorted(side.keys())}; G={stats.get('G')} A={stats.get('A')} FOW={stats.get('FOW')} TOI={stats.get('TOI')} SV={stats.get('SV')}")

            teams[team_id] = {
                "id": team_id,
                "name": names[team_id],
                "stats": stats,
                "raw": raw,
                "ineligible_goalies": ineligible,
            }

            pair.append(
                names[team_id]
            )

        if len(pair) == 2:
            pairs.append(
                sorted(pair)
            )

    # ESPN can occasionally omit untouched teams.
    for team_id, name in names.items():
        teams.setdefault(
            team_id,
            {
                "id": team_id,
                "name": name,
                "stats": {
                    cat["key"]: None
                    for cat in CATEGORIES
                },
                "raw": {},
                "ineligible_goalies": False,
            },
        )

    # Stable ordering prevents false file changes caused only by
    # ESPN returning teams or matchups in a different order.
    sorted_teams = sorted(
        teams.values(),
        key=lambda team: int(team["id"]),
    )

    sorted_pairs = sorted(
        pairs,
        key=lambda pair: tuple(pair),
    )

    return {
        "week": week,
        "teams": sorted_teams,
        "pairs": sorted_pairs,
    }


def has_real_stats(week_data: dict | None) -> bool:
    if not week_data:
        return False

    for team in week_data.get("teams", []):
        stats = team.get("stats", {})

        for key in REAL_DATA_KEYS:
            value = stats.get(key)

            if value is None:
                continue

            try:
                if float(value) != 0:
                    return True
            except (TypeError, ValueError):
                continue

    return False


def get_current_scoring_period(
    client: requests.Session,
    base: dict,
    current_week: int,
    periods: dict[int, list[int]],
) -> int:

    scoreboard = get_json(
        client,
        params=[
            ("view", "mScoreboard"),
        ],
    )

    status = base.get("status", {})

    # In ESPN Fantasy Hockey scoringPeriodId is a daily period, while
    # currentMatchupPeriod is the weekly H2H matchup number. Do not validate
    # the daily scoring period against scheduleSettings.matchupPeriods:
    # those values are not a reliable day mapping for this league.
    candidates = [
        scoreboard.get("scoringPeriodId"),
        status.get("currentScoringPeriod"),
        status.get("latestScoringPeriod"),
        base.get("scoringPeriodId"),
    ]

    for candidate in candidates:
        if candidate is None:
            continue

        try:
            scoring_period = int(candidate)
        except (TypeError, ValueError):
            continue

        if scoring_period > 0:
            print(
                "ESPN periods: "
                f"matchup={current_week}, "
                f"scoring={scoring_period}, "
                f"latest={status.get('latestScoringPeriod')}"
            )

            return scoring_period

    raise RuntimeError(
        "Не удалось определить текущий ESPN scoringPeriodId."
    )

def has_added_play(candidate: dict, baseline: dict) -> bool:
    """Identify a strictly newer cumulative same-week snapshot.

    Accept only complete matching team/pair sets, no regressions in counting
    categories, and actual additional game activity (not just a timestamp).
    A statistic correction may cause a regression; in that case keep the
    normal current-period response and let the next normal poll handle it.
    """
    if candidate.get("week") != baseline.get("week") or candidate.get("pairs") != baseline.get("pairs"):
        return False
    old = {t["id"]: t["stats"] for t in baseline.get("teams", [])}
    new = {t["id"]: t["stats"] for t in candidate.get("teams", [])}
    if not old or old.keys() != new.keys() or len(old) != 16:
        return False
    activity = 0.0
    for team_id in old:
        for key in REAL_DATA_KEYS:
            a = old[team_id].get(key)
            b = new[team_id].get(key)
            if a is None or b is None:
                return False
            try:
                delta = float(b) - float(a)
            except (TypeError, ValueError):
                return False
            if delta < -1e-8:
                return False
            if key in {"TOI", "SV", "G", "A"}:
                activity += delta
    return activity > 0


def fetch_current_week(
    client: requests.Session,
    week: int,
    scoring_period: int,
    scoring_ids: list[int],
    names: dict[int, str],
    previous_week: dict | None = None,
) -> tuple[dict, int]:

    # ESPN's current scoringPeriodId can already point at the new calendar
    # day before that day's fantasy totals are populated. In that case the
    # latest usable cumulative matchup snapshot is often the previous daily
    # scoring period. Try the current day and several recent daily periods
    # instead of falling back to the weekly matchup number.
    candidates: list[int] = [
        period
        for period in range(
            scoring_period,
            max(0, scoring_period - 8),
            -1,
        )
        if period > 0
    ]

    seen: set[int] = set()
    unique_candidates: list[int] = []

    for period in candidates:
        if period in seen:
            continue

        seen.add(period)
        unique_candidates.append(period)

    last_result: dict | None = None

    for candidate in unique_candidates:
        print(
            f"Проверяем matchup {week}, "
            f"scoring period {candidate}"
        )

        result = fetch_week(
            client,
            week,
            candidate,
            names,
        )

        last_result = result

        if has_real_stats(result):
            print(
                f"Найдены данные ESPN: "
                f"matchup {week}, "
                f"scoring period {candidate}"
            )

            # A nonzero response can still be yesterday's identical totals.
            # When that happens, check the default and immediately preceding
            # daily snapshot before waiting for ESPN's normal poll.
            if previous_week and result == previous_week:
                best = result
                best_period = candidate
                for other_period in (None, candidate - 1):
                    if other_period is not None and other_period <= 0:
                        continue
                    try:
                        alternate = fetch_week(client, week, other_period, names)
                    except (requests.RequestException, RuntimeError, ValueError) as exc:
                        print(f"Alternate ESPN snapshot {other_period}: {type(exc).__name__}")
                        continue
                    print(f"Alternate ESPN snapshot {other_period}: "
                          f"{'unchanged' if alternate == result else 'different'}; "
                          f"additional cumulative activity={has_added_play(alternate, best)}")
                    if has_added_play(alternate, best):
                        best = alternate
                        best_period = other_period if other_period is not None else candidate
                # Browser matchup box scores can be newer than the combined
                # scoreboard view. On a regular refresh (not each retry),
                # compare the official alternate views with the same week.
                if best == result and os.environ.get("GITHUB_JOB") == "refresh":
                    for views, period, filter_flag, endpoint in [
                        (("mMatchupScore",), candidate, True, None),
                        (("mMatchup",), candidate, True, None),
                        (("mBoxscore",), candidate, True, None),
                        (("mMatchupScore", "mBoxscore"), candidate, True, None),
                        (("mMatchupScore",), candidate, False, None),
                        (("mMatchupScore", "mScoreboard"), candidate + 1, True, None),
                        (("mMatchupScore", "mScoreboard"), candidate,
                         True, API.replace("lm-api-reads.fantasy.espn.com", "fantasy.espn.com")),
                    ]:
                        try:
                            print(f"ESPN probe: views={views}, period={period}, filtered={filter_flag}, alternate_host={bool(endpoint)}")
                            alternate = fetch_week(client, week, period, names, views, filter_flag, endpoint, True)
                        except (requests.RequestException, RuntimeError, ValueError) as exc:
                            print(f"Probe unavailable: {type(exc).__name__}")
                            continue
                        print(f"Probe additional cumulative activity={has_added_play(alternate, best)}")
                        if has_added_play(alternate, best):
                            best = alternate
                            best_period = period
                            break
                return best, best_period
            return result, candidate

    if last_result is not None:
        print(
            f"ESPN пока не вернул ненулевую статистику "
            f"для matchup {week} в последних daily scoring periods."
        )

        return last_result, scoring_period

    raise RuntimeError(
        f"Не удалось загрузить текущую неделю {week}."
    )


def load_previous() -> dict:
    path = ROOT / "data.json"

    if not path.exists():
        return {
            "weeks": {}
        }

    return json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )


def comparable_payload(payload: dict) -> dict:
    """Return payload without metadata that changes only because a check ran."""

    return {
        key: value
        for key, value in payload.items()
        if key != "updated"
    }


def main() -> None:
    client = session()

    previous = load_previous()

    previous_weeks = (
        previous.get("weeks", {})
    )

    base = get_json(
        client,
        params=[
            ("view", "mTeam"),
            ("view", "mSettings"),
            ("view", "mStandings"),
            ("view", "mMatchup"),
        ],
    )

    names = {
        int(team["id"]): team_name(team)
        for team in base.get(
            "teams",
            [],
        )
    }

    if not names:
        raise RuntimeError(
            "ESPN не вернул список команд лиги."
        )

    status = base.get(
        "status",
        {},
    )

    current = int(
        status.get(
            "currentMatchupPeriod"
        )
        or 1
    )

    periods = matchup_periods(
        base.get(
            "settings",
            {},
        )
    )

    current_scoring = (
        get_current_scoring_period(
            client,
            base,
            current,
            periods,
        )
    )

    weeks: dict[str, dict] = {}

    # Refresh every played week on every run.
    # This allows ESPN stat corrections from completed weeks
    # to flow into the dashboard automatically.
    for week in range(
        1,
        current + 1,
    ):

        week_key = str(week)

        scoring_ids = periods.get(
            week,
            [week],
        )

        previous_week = (
            previous_weeks.get(
                week_key
            )
        )

        if week == current:
            week_data, used_period = (
                fetch_current_week(
                    client=client,
                    week=week,
                    scoring_period=current_scoring,
                    scoring_ids=scoring_ids,
                    names=names,
                    previous_week=previous_week,
                )
            )

            # Do not wipe valid existing stats if ESPN temporarily
            # returns an empty current-week response.
            if (
                not has_real_stats(week_data)
                and has_real_stats(previous_week)
            ):
                print(
                    f"ESPN вернул пустую текущую неделю {week}. "
                    "Сохраняем предыдущие данные."
                )

                week_data = previous_week

            else:
                print(
                    f"Текущая неделя {week}: "
                    f"использован scoring period {used_period}"
                )

            weeks[week_key] = week_data

        else:
            scoring_period = max(
                scoring_ids
            )

            print(
                f"Проверяем завершённую неделю {week}, "
                f"scoring period {scoring_period}"
            )

            week_data = fetch_week(
                client,
                week,
                scoring_period,
                names,
            )

            # Finished matchups should never suddenly become empty.
            # Preserve the last valid copy if ESPN has a temporary issue.
            if (
                not has_real_stats(week_data)
                and has_real_stats(previous_week)
            ):
                print(
                    f"ESPN вернул пустую неделю {week}. "
                    "Сохраняем предыдущие данные."
                )

                week_data = previous_week

            weeks[week_key] = week_data

    new_payload = {
        "league": (
            base
            .get("settings", {})
            .get(
                "name",
                "Don Cherry Cup",
            )
        ),
        "league_id": LEAGUE_ID,
        "season_id": SEASON_ID,
        "current_week": current,
        "categories": [
            {
                key: cat[key]
                for key in (
                    "key",
                    "label",
                    "lower",
                    "format",
                )
            }
            for cat in CATEGORIES
        ],
        "weeks": weeks,
    }

    # Compare only meaningful ESPN data.
    # "updated" itself must not create a new commit every hour.
    if (
        comparable_payload(previous)
        == comparable_payload(new_payload)
    ):
        print(
            "ESPN проверен: изменений данных нет. "
            "data.json не изменяем."
        )

        return

    new_payload["updated"] = datetime.now(
        ZoneInfo("Europe/Moscow")
    ).strftime(
        "%Y-%m-%d %H:%M МСК"
    )

    # Keep a predictable field order in data.json.
    payload = {
        "league": new_payload["league"],
        "league_id": new_payload["league_id"],
        "season_id": new_payload["season_id"],
        "updated": new_payload["updated"],
        "current_week": new_payload["current_week"],
        "categories": new_payload["categories"],
        "weeks": new_payload["weeks"],
    }

    output_path = (
        ROOT / "data.json"
    )

    output_path.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        f"Данные ESPN изменились. "
        f"Обновлено: {payload['league']}, "
        f"неделя {current}, "
        f"команд {len(names)}"
    )


if __name__ == "__main__":
    main()
