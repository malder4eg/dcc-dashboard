#!/usr/bin/env python3
"""Read-only, manual NMC companion to DCC NHL Fantasy Radar.

Run: python nmc_manual.py --output nmc_snapshot.json [--previous prior.json]
Requires Python 3.10+ and lxml. No cookies, credentials, roster writes, scheduled
jobs or GitHub pushes. The saved snapshot is local/private by default.
--cache is for offline verification of a previously downloaded inspection.
"""
from __future__ import annotations
import argparse, concurrent.futures, json, re, time, unicodedata, urllib.request
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse
from lxml import html

BASE='https://hockey.fantasysports.yahoo.com/hockey/2670/'
PORTAL='https://salpadeine.github.io/mandela/data.json'
RADAR='https://malder4eg.github.io/dcc-dashboard/ducks-radar-7c91e4f2/radar.json'
CATS=['G','A','P','+/-','PIM','PPP','SOG','FW','HIT','BLK','W','GAA','SV','SHO']
SCATS=CATS[:10]; GCATS=['W','GA*','GAA','SV','SHO']; YCAT=SCATS+GCATS
ALIASES={'LA':'LAK','NJ':'NJD','SJ':'SJS','TB':'TBL','UTA':'UTA','UTAH':'UTA','MON':'MTL','WAS':'WSH'}
def norm(s): return ''.join(c for c in unicodedata.normalize('NFKD',s).casefold() if c.isalnum() and not unicodedata.combining(c))
def club(s): return ALIASES.get(s,s)
def clean(el): return ' '.join(el.text_content().split())
def number(s):
    s=s.replace(',','').strip()
    if s in ('','-','–','—'): return None
    try: return int(s)
    except ValueError:
        try: return float(s)
        except ValueError: return s
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=30) as r:
        return r.read()
def doc(b): return html.fromstring(b)
def title(t): return t.findtext('.//title') or ''
def rows(t): return t.xpath('.//tr')
def cells(r): return [clean(x) for x in r.xpath('./td|./th')]
def player(r):
    a=r.xpath('.//a[contains(concat(" ",normalize-space(@class)," ")," name ") and @data-ys-playerid]')
    if len(a)!=1: return None
    a=a[0]; n=a.getparent().getparent()
    p=n.xpath('.//span[contains(@class,"Fz-xxs")]')
    teampos=next((clean(x) for x in p if re.match(r'^.+ - [A-Z,]+$',clean(x))), '')
    match=re.match(r'^(.+) - ([A-Z,]+)$',teampos)
    status=n.xpath('.//span[contains(@class,"ysf-player-status")]')
    return {'id':a.get('data-ys-playerid'),'name':clean(a),'club':club(match.group(1)) if match else '',
            'positions':match.group(2).split(',') if match else [],
            'injury':clean(status[0]) if status else ''}
def roster(t,tid,expected):
    assert f'Nelson Mandela Cup - {expected} |' in title(t),(tid,title(t))
    out=[]
    for tab in t.xpath('//table'):
        hdr=next((cells(r) for r in rows(tab) if 'Pos' in cells(r) and ('Forwards/Defensemen' in cells(r) or 'Goaltenders' in cells(r))),None)
        if not hdr: continue
        cats=GCATS if 'Goaltenders' in hdr else SCATS
        for r in rows(tab):
            p=player(r)
            if not p: continue
            c=cells(r); slot=r.xpath('.//span[@data-pos]')
            if not slot or len(c)!=12+len(cats): raise ValueError(f'Unexpected roster row {tid} {p["name"]}: {len(c)}')
            p.update(team_id=tid,team=expected,slot=slot[0].get('data-pos'),status='OWNED',toi=c[10],
                     roster_pct=c[9],current_rank=number(c[6]),stats=dict(zip(cats,map(number,c[11:-1]))))
            out.append(p)
    assert 20<=len(out)<=29 and len({p['id'] for p in out})==len(out),(tid,len(out))
    selected=t.xpath('//select[@name="date"]/option[@selected]')
    return {'id':tid,'name':expected,'yahoo_date':clean(selected[0]) if selected else None,'players':out}
def available(t,kind):
    assert 'Player List' in title(t),title(t)
    out=[]; cats=GCATS if kind=='G' else SCATS
    for r in rows(t.xpath('//table')[0]):
        p=player(r)
        if not p: continue
        c=cells(r); assert len(c)==12+len(cats),(p['name'],len(c))
        status=c[4]; assert status=='FA' or status.startswith('W'),(p['name'],status)
        p.update(status=status,gp=number(c[5]),current_rank=number(c[7]),roster_pct=c[8],toi=c[10],
                 stats=dict(zip(cats,map(number,c[11:-1]))))
        out.append(p)
    nxt=[a.get('href') for a in t.xpath('//a[contains(@href,"count=")]') if 'Next 25' in clean(a)]
    return out, urljoin(BASE,nxt[0]) if nxt else None
def standings(t):
    tab=t.xpath('//table')[0]; out=[]
    for r in rows(tab):
        c=cells(r); a=r.xpath('.//a[contains(@href,"/hockey/2670/")]')
        if len(c)!=9 or not re.fullmatch(r'\d+',c[0]):continue
        tid=next((int(m.group(1)) for x in a if (m:=re.search(r'/hockey/2670/(\d+)(?:$|[?/#])',x.get('href','')))),None)
        if tid: out.append(dict(id=tid,rank=int(c[0]),name=c[1],record=c[2],pct=number(c[3]),points=number(c[5]),waiver=number(c[7]),moves=number(c[8])))
    assert len(out)==14 and {p['id'] for p in out}==set(range(1,15)),out
    return sorted(out,key=lambda a:a['rank'])
def season(t):
    tab=t.xpath('//table')[1]; out={}
    for r in rows(tab):
        c=cells(r)
        if len(c)==18 and re.match(r'^\d+\.?$',c[0]):
            vals=c[3:13]+c[14:18]
            out[c[1]]=dict(zip(CATS,map(number,vals)))
    assert len(out)==14, len(out)
    return out
def matchup(t, names):
    for tab in t.xpath('//table'):
        rr=rows(tab)
        if rr and all(k in cells(rr[0]) for k in ('Team','GAA','SHO','FW')):
            out=[]
            for r in rr[1:]:
                c=cells(r)
                if c and c[0] in names and len(c)>=17:out.append({'team':c[0],'stats':dict(zip(YCAT,map(number,c[1:16]))),'won':number(c[16])})
            assert len(out)==2, out
            return out
    raise ValueError('Yahoo matchup totals not found')
def drops(t):
    result=[]
    for r in rows(t.xpath('//table')[0]):
        ts=r.xpath('.//span[contains(@class,"F-timestamp")]')
        team=r.xpath('.//a[contains(@class,"Tst-team-name")]')
        for d in r.xpath('.//div[h6]'):
            if not any('To Waivers' in clean(h) or 'Free Agent' in clean(h) for h in d.xpath('./h6')):continue
            if 'To Waivers' not in clean(d):continue
            a=d.xpath('./a[contains(@href,"/nhl/players/") and not(contains(@href,"/news"))]')
            if not a:continue
            result.append({'id':a[0].get('href').rstrip('/').split('/')[-1],'name':clean(a[0]),'from_team':clean(team[0]) if team else None,'yahoo_time':clean(ts[0]) if ts else None})
    return result
def radar_matches(radar, av, owned, roster_complete, availability_complete):
    by=Counter(norm(p['name']) for p in av)
    own_names={norm(p['name']) for p in owned}
    amap={norm(p['name']):p for p in av if by[norm(p['name'])]==1}
    out=[]
    own_ids={q['id'] for q in owned}
    for s in radar.get('signals',[]):
        k=norm(s['name']); p=amap.get(k)
        if not p or k in own_names or p['id'] in own_ids:continue
        if p['club']!=club(s['nhl_team']):continue
        out.append({'yahoo':p,'signal':s,'availability_verified':bool(roster_complete and availability_complete)})
    return out
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default='nmc_snapshot.json');parser.add_argument('--previous');parser.add_argument('--cache',type=Path)
    args=parser.parse_args(); cache=args.cache
    started=datetime.now(timezone.utc); errors=[]
    def read(name,url):
        if cache:return (cache/name).read_bytes()
        return get(url)
    l=doc(read('league.html',BASE[:-1])); st=standings(l); names={a['id']:a['name'] for a in st}
    links=[a.get('href') for a in l.xpath('//a[contains(@href,"/matchup?")]') if 'View Matchup' in clean(a)]
    target=next(h for h in links if re.search(r'(?:mid1|mid2)=12(?:&|$)',h))
    week=int(re.search(r'week=(\d+)',target).group(1))
    sources={'league':BASE[:-1],'rosters':BASE+'{id}?stat1=S&stat2=S_2026','available':BASE+'players','matchup':urljoin(BASE,target),'standings':BASE+'standings?opt_out=1','transactions':BASE+'transactions?transactionsfilter=drop','portal':PORTAL,'radar':RADAR}
    teamdata=[]
    def fetch_roster(tid):
        return roster(doc(read(f'roster{tid:02}.html',BASE+f'{tid}?stat1=S&stat2=S_2026')),tid,names[tid])
    with concurrent.futures.ThreadPoolExecutor(4) as ex:
        fut={ex.submit(fetch_roster,i):i for i in range(1,15)}
        for f in concurrent.futures.as_completed(fut):
            try: teamdata.append(f.result())
            except Exception as e: errors.append(f'Roster {fut[f]}: {e}')
    teamdata.sort(key=lambda t:t['id'])
    owned=[p for t in teamdata for p in t['players']]
    duplicate_owned=[k for k,v in Counter(p['id'] for p in owned).items() if v>1]
    roster_complete=len(teamdata)==14 and not duplicate_owned
    if not roster_complete:errors.append(f'Roster incomplete: {len(teamdata)}/14; duplicate IDs: {duplicate_owned}')
    av=[]; coverage={}
    for kind,initial in [('P','players'),('G','goalie00.html')]:
        url=BASE+f'players?status=A&eteam=ALL&fteam=NONE&pos={kind}&cut_type=33&stat1=S_S_2026&myteam=0&sort=AR&sdir=1'
        seen=set(); completed=False
        for i in range(100):
            try:
                if urlparse(url).hostname!='hockey.fantasysports.yahoo.com':raise ValueError('Unexpected pagination host')
                filename=f'avail_{kind}_{i:03}.html'
                batch,nxt=available(doc(read(filename,url)),kind)
                ids={p['id'] for p in batch}
                if len(ids)!=len(batch) or seen&ids:raise ValueError('Duplicate IDs in pagination')
                seen |= ids; av.extend(batch)
                if not nxt:completed=True;break
                url=nxt
                if not cache:time.sleep(.35)
            except Exception as e: errors.append(f'{kind} page {i}: {e}');break
        coverage[kind]={'count':len(seen),'complete':completed,'pages':i+1}
    overlap=set(p['id'] for p in av)&set(p['id'] for p in owned)
    duplicate_available=[k for k,v in Counter(p['id'] for p in av).items() if v>1]
    availability_complete=all(x['complete'] for x in coverage.values()) and coverage['P']['count']>=100 and coverage['G']['count']>=10 and not overlap and not duplicate_available
    if overlap or duplicate_available:errors.append(f'Conflicting Yahoo IDs (possibly transfers during fetch): {sorted(overlap)}; duplicates: {duplicate_available}')
    av=[p for p in av if p['id'] not in overlap and p['id'] not in duplicate_available]
    m=matchup(doc(read('matchup.html',sources['matchup'])),set(names.values()))
    assert names[12] in {x['team'] for x in m}
    se=season(doc(read('standings_classic.html',sources['standings'])))
    try: tr=drops(doc(read('drops.html',sources['transactions'])))
    except Exception as e: tr=[];errors.append(f'Yahoo transactions: {e}')
    settings=doc(read('settings.html',BASE+'settings'))
    rules={c[0]:c[1] for r in rows(settings.xpath('//table')[0]) if len(c:=cells(r))==2 and c[0] in ['Scoring Type:','Max Acquisitions per Week:','Min goalie appearances per team per week:','Waiver Time:','Roster Positions:','Weekly Deadline:','Forwards/Defensemen Stat Categories:','Goaltenders Stat Categories:']}
    try: portal=json.loads(read('data.json',PORTAL))
    except Exception as e: portal={};errors.append(f'NMC portal: {e}')
    try: rad=json.loads(read('radar.json',RADAR))
    except Exception as e: rad={};errors.append(f'DCC Radar: {e}')
    pweek=portal.get('weeks',{}).get(str(week),{}); pt={p['name']:p['stats'] for p in pweek.get('teams',[])}
    portal_match=all(x['team'] in pt and x['stats']==pt[x['team']] for x in m)
    try:
        # Official schedule includes all clubs without repeating lineup research.
        ds=(started.astimezone(timezone(timedelta(hours=-5))).date()).isoformat()
        sched={}
        inputs=sorted(cache.glob('schedule-*.json')) if cache else [ds,(started+timedelta(days=7)).date().isoformat()]
        for d in inputs:
            sd=json.loads(d.read_bytes() if isinstance(d,Path) else get('https://api-web.nhle.com/v1/schedule/'+d))
            for day in sd['gameWeek']:
                sched[day['date']]=[{'away':g['awayTeam']['abbrev'],'home':g['homeTeam']['abbrev'],'start':g.get('startTimeUTC')} for g in day['games']]
    except Exception as e: sched={};errors.append(f'NHL schedule: {e}')
    diff=[]
    if args.previous:
        prior=json.loads(Path(args.previous).read_text());old={p['id']:p for t in prior['rosters'] for p in t['players']};now={p['id'] for p in owned}
        if prior.get('league_id')==2670 and prior.get('roster_complete') and roster_complete:
            diff=[{'old_owner':p['team'],'player':p,'current':next((a for a in av if a['id']==pid),None)} for pid,p in old.items() if pid not in now]
    out={'schema_version':1,'league_id':2670,'my_team_id':12,'checked_at_utc':datetime.now(timezone.utc).isoformat(),'started_at_utc':started.isoformat(),'mode':'cached_verification' if cache else 'manual_live','sources':sources,
         'week':week,'rules':rules,'standings':st,'season_totals':se,'matchup':m,'portal':{'updated':portal.get('updated'),'week':portal.get('current_week'),'teams':len(pt),'my_matchup_agrees':portal_match},'rosters':teamdata,
         'roster_complete':roster_complete,'owned_unique':len({p['id'] for p in owned}),'availability_complete':availability_complete,
         'availability_coverage':coverage,'available':av,'recent_drops':tr,'since_previous':diff,'radar':{k:rad.get(k) for k in ['updated','latest_final_game_date','complete','counts']},'radar_candidates':radar_matches(rad,av,owned,roster_complete,availability_complete),'schedule':sched,'errors':errors}
    Path(args.output).write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print(json.dumps({k:out[k] for k in ['checked_at_utc','week','roster_complete','owned_unique','availability_complete','availability_coverage','portal','radar','errors']},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
