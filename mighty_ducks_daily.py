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

def game_rows(game):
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
    for period in landing["summary"]["scoring"]:
        for goal in period["goals"]:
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
                assert sa==sv+ga, f"Goalie totals mismatch {gid} {pid}"
                stats={"toi":toi,"sv":sv,"sa":sa,"ga":ga,"w":int(p.get("decision")=="W"),"decision":p.get("decision"),"starter":p.get("starter"),"gaa":round(ga*3600/toi,4) if toi else None,"sv_pct":sv/sa if sa else None,"so":int(toi>0 and ga==0 and opp["score"]==0 and sum(seconds(g["toi"])>0 for g in groups["goalies"])==1)}
            else:
                stats={k:p[v] for k,v in {"g":"goals","a":"assists","pts":"points","plus_minus":"plusMinus","sog":"sog","hit":"hits","blk":"blockedShots"}.items()}
                stats.update(toi=toi,ppp=p["powerPlayPoints"],shp=special[pid]["sh"],fow=face[pid]["wins"],fo=face[pid]["attempts"],ev_toi=None,pp_toi=None,sh_toi=None)
                assert stats["ppp"]==special[pid]["pp"], f"PP points mismatch {gid} {pid}"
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
    # The existing radar map intentionally excludes goalies. Resolve them from the official NHL goalie season registry.
    season=int(date[:4]) if int(date[5:7])>=9 else int(date[:4])-1
    response=requests.get("https://api.nhle.com/stats/rest/en/goalie/summary",params={"isAggregate":"false","isGame":"false","sort":"[]","limit":100,"start":0,"factCayenneExp":"gamesPlayed>=1","cayenneExp":f"seasonId={season}{season+1} and gameTypeId=2"},timeout=35)
    response.raise_for_status()
    goalie_registry=response.json()["data"]
    for eid,p in own.items():
        if p["position"]=="G" and not by_espn[eid]:
            ids={g["playerId"] for g in goalie_registry if norm(g["goalieFullName"])==norm(p["name"])}
            if len(ids)==1:
                by_espn[eid]=[{"nhl_player_id":ids.pop()}]
    games=get("score/"+date)["games"]
    assert all(g["gameState"] in ("FINAL","OFF") for g in games), "Games pending"
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=[r for group in pool.map(game_rows,games) for r in group]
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
    tmp=OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    tmp.replace(OUT)
    print(snapshot["game_date"],snapshot["coverage"])
