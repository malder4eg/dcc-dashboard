"""Build a compact, independently verified Mighty Ducks nightly snapshot."""
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import argparse
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
DIR = ROOT / "ducks-radar-7c91e4f2"
OUT = DIR / "mighty_ducks_daily.json"
API = "https://api-web.nhle.com/v1/"
MSK = ZoneInfo("Europe/Moscow")

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def get(path):
    with requests.Session() as s:
        s.mount("https://", HTTPAdapter(max_retries=Retry(total=2, backoff_factor=1, status_forcelist=[429,500,502,503,504])))
        r = s.get(API + path, timeout=30, headers={"User-Agent":"DCC-personal-daily/1.0"})
        r.raise_for_status()
        return r.json()

def norm(s):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s).encode("ascii","ignore").decode().lower())

def seconds(s):
    m, sec = map(int, s.split(":"))
    return m*60+sec

def name(p):
    v=p["name"]
    return v["default"] if isinstance(v,dict) else v

def game_rows(game, owned_goalie_ids=frozenset()):
    gid=game["id"]
    b=get(f"gamecenter/{gid}/boxscore")
    assert b["gameState"] in ("FINAL","OFF"), f"Nonfinal boxscore {gid}"
    landing=get(f"gamecenter/{gid}/landing")
    pbp=get(f"gamecenter/{gid}/play-by-play")
    special=defaultdict(Counter)
    face=defaultdict(Counter)
    for play in pbp["plays"]:
        if play.get("typeDescKey")=="faceoff":
            d=play["details"]
            face[d["winningPlayerId"]]["wins"]+=1
            face[d["winningPlayerId"]]["attempts"]+=1
            face[d["losingPlayerId"]]["attempts"]+=1
    scoring = landing["summary"]["scoring"]
    reg_ot_goals = Counter()
    for period in scoring:
        if period["periodDescriptor"]["periodType"] == "SO":
            continue
        for goal in period["goals"]:
            reg_ot_goals[goal["teamAbbrev"]["default"]] += 1
            if goal.get("strength") in ("pp","sh"):
                for pid in [goal["playerId"]]+[a["playerId"] for a in goal.get("assists",[])]:
                    special[pid][goal["strength"]]+=1
    rows=[]
    for side, other in [("home","away"),("away","home")]:
        team=b[side+"Team"]
        opp=b[other+"Team"]
        groups=b["playerByGameStats"][side+"Team"]
        assert len(groups["forwards"])+len(groups["defense"])>=17, f"Missing skaters {gid} {side}"
        assert groups["goalies"], f"Missing goalies {gid} {side}"
        for p in groups["forwards"]+groups["defense"]+groups["goalies"]:
            pid=p["playerId"]
            toi=seconds(p["toi"])
            goalie=p in groups["goalies"]
            if goalie:
                sa=p["shotsAgainst"]; ga=p["goalsAgainst"]; sv=p["saves"]
                # A contradictory box score for another team's fantasy goalie
                # should not stop the personal snapshot from being published.
                if pid in owned_goalie_ids:
                    assert sa == sv + ga, f"Goalie totals mismatch {gid} {pid}"
                stats={"toi":toi,"sv":sv,"sa":sa,"ga":ga,"w":int(p.get("decision")=="W"),"decision":p.get("decision"),"starter":p.get("starter"),"gaa":round(ga*3600/toi,4) if toi else None,"sv_pct":sv/sa if sa else None,"so":int(toi>0 and ga==0 and reg_ot_goals[opp["abbrev"]]==0 and sum(seconds(g["toi"])>0 for g in groups["goalies"])==1)}
            else:
                stats={k:p[v] for k,v in {"g":"goals","a":"assists","pts":"points","plus_minus":"plusMinus","sog":"sog","hit":"hits","blk":"blockedShots"}.items()}
                stats.update(toi=toi,ppp=special[pid]["pp"],shp=special[pid]["sh"],fow=face[pid]["wins"],fo=face[pid]["attempts"],ev_toi=None,pp_toi=None,sh_toi=None)
                if "powerPlayPoints" in p:
                    assert stats["ppp"] == p["powerPlayPoints"], f"PP points mismatch {gid} {pid}"
            rows.append(dict(nhl_player_id=pid,name=name(p),nhl_team=team["abbrev"],opponent=opp["abbrev"],team_goals=team["score"],game_id=gid,goalie=goalie,played=toi>0,stats=stats))
    return rows

def build(date):
    index=load(ROOT/"players/index.json")
    analysis=load(ROOT/"analysis.json")
    mapping=load(DIR/"player_map.json")
    assert index["complete"] and analysis["complete"]
    assert index["updated"]==analysis["updated"], "ESPN snapshots differ"
    roster=next(t["roster"] for t in analysis["teams"] if t["id"]==12)
    own={p["id"]:p for p in index["players"] if p.get("on_team_id")==12}
    assert set(own)=={r["player_id"] for r in roster}, "Roster ownership mismatch"
    by_espn=defaultdict(list)
    for p in mapping["mapped"]:
        by_espn[p["espn_player_id"]].append(p)
    # The shared radar map excludes goalies. Resolve them by exact name against
    # their official NHL club rosters, not the season statistics endpoint.
    stats_season = int(date[:4]) - (int(date[5:7]) < 9)
    season = f"{stats_season}{stats_season + 1}"
    aliases = {"LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL"}
    teams = {t["id"]: t["abbrev"] for t in analysis["pro_teams"]}
    goalie_rosters = {}
    for eid, p in own.items():
        if p["position"] != "G" or by_espn[eid]:
            continue
        club = teams.get(p["pro_team_id"])
        if not club or club == "FA":
            raise ValueError(f"No NHL club for goalie: {p['name']}")
        club = aliases.get(club, club)
        if club not in goalie_rosters:
            goalie_rosters[club] = get(f"roster/{club}/{season}")["goalies"]
        ids = {
            g["id"] for g in goalie_rosters[club]
            if norm(f"{g['firstName']['default']} {g['lastName']['default']}") == norm(p["name"])
        }
        if len(ids) != 1:
            raise ValueError(f"Unresolved NHL goalie: {p['name']} ({club})")
        by_espn[eid] = [{"nhl_player_id": ids.pop()}]
    scoreboard = get("score/" + date)
    assert scoreboard["currentDate"] == date, f"Wrong NHL scoreboard date: {date}"
    games = scoreboard["games"]
    expected = next(d["numberOfGames"] for d in scoreboard["gameWeek"] if d["date"] == date)
    assert len(games) == expected, f"Incomplete schedule for {date}: {len(games)}/{expected}"
    assert all(g["gameState"] in ("FINAL","OFF") for g in games), "Games pending"
    owned_goalie_ids = {
        entry["nhl_player_id"] for eid, p in own.items()
        if p["position"] == "G" for entry in by_espn[eid]
    }
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=[r for group in pool.map(lambda game: game_rows(game, owned_goalie_ids), games) for r in group]
    result=[]
    for slot in roster:
        eid=slot["player_id"]; p=own[eid]
        mapped=by_espn[eid]
        assert len(mapped)==1, f"Unresolved NHL mapping: {p['name']}"
        mid=mapped[0]["nhl_player_id"]
        hits=[r for r in rows if r["nhl_player_id"]==mid]
        conflicts=[r for r in rows if norm(r["name"])==norm(p["name"]) and r["nhl_player_id"]!=mid]
        assert not conflicts, f"Mapping conflict {p['name']}"
        for r in hits:
            assert r["goalie"]==(p["position"]=="G"), f"Position mismatch {p['name']}"
        result.append(dict(espn_player_id=eid,nhl_player_id=mid,name=p["name"],slot=slot["slot"],position=p["position"],games=hits))
    # Optional TOI splits and recent baseline from existing local collector; no network history download.
    history_path=DIR/"history.json"
    if history_path.exists():
        history=load(history_path).get("players",{})
        for p in result:
            h=history.get(str(p["nhl_player_id"]),{}).get("games",[])
            prior=sorted([g for g in h if g.get("final") and g.get("game_date","")<date and g.get("toi") is not None],key=lambda g:g["game_date"])[-5:]
            p["prior_toi_games"]=len(prior)
            p["prior_mean_toi"]=round(sum(g["toi"] for g in prior)/len(prior),1) if prior else None
            for r in p["games"]:
                match=next((g for g in h if g.get("final") and g.get("game_id")==r["game_id"]),{})
                if not r["goalie"]:
                    for k in ("ev_toi","pp_toi","sh_toi"):
                        r["stats"][k]=match.get(k)
    return dict(schema_version=1,game_date=date,generated_at=datetime.now(timezone.utc).isoformat(),espn_updated=index["updated"],complete=True,team_id=12,coverage=dict(scheduled_games=len(games),final_games=len(games),pending_games=0,incomplete_final_games=[],roster_count=len(result),mapped_roster_count=len(result),played_skaters=sum(r["played"] and not r["goalie"] for p in result for r in p["games"]),played_goalies=sum(r["played"] and r["goalie"] for p in result for r in p["games"])),source="NHL score, boxscore, landing, play-by-play; ESPN current roster; local NHL history for optional TOI",players=result)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--date",default=(datetime.now(MSK).date()-timedelta(days=1)).isoformat())
    args=parser.parse_args()
    snapshot=build(args.date)
    if OUT.exists():
        previous = load(OUT)
        if all(previous.get(k) == v for k, v in snapshot.items() if k != "generated_at"):
            print(snapshot["game_date"], "verified snapshot already current")
            raise SystemExit(0)
    tmp=OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    tmp.replace(OUT)
    print(snapshot["game_date"],snapshot["coverage"])
