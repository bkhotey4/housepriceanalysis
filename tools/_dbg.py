import sys,os,zipfile,collections,json
sys.path.insert(0,'.')
from core import buildcase as B, permits as P, taiwan
from tools import build_buildcase as BB
z=zipfile.ZipFile(BB.cached_path()); names={n.split("/")[-1].lower():n for n in z.namelist()}
bank=json.load(open('data/landbank.json'))['items']; rd=lambda n:z.read(names[n]).decode('utf-8-sig','replace')
no=collections.Counter(); ex=[]; latest=""
for c in taiwan.COUNTIES:
    k=c['code'].lower()
    if k+'_lvr_buildcase.csv' not in names: continue
    cs,_=B.parse_cases(rd(k+'_lvr_buildcase.csv')); ls=B.parse_lands(rd(k+'_lvr_buildingland.csv')); latest=max([latest]+[x['date'] for x in cs])
    if k in 'oi': print(k,collections.Counter(x['dist'] for x in cs), [(x['dist'],x['street'],ls.get(x['id'],[''])[0]) for x in cs[:4]])
    for x in cs:
        l=ls.get(x['id'])
        if not l: no['noland']+=1; ex.append((k,x['id'],x['name'],x['street']))
        elif not any(P.sites_of(t) for t in l): no['unparsed']+=1; ex.append((k,l[:2]))
        x['sites']=[s for t in l or [] for s in P.sites_of(t)]
    for it in bank:
        if it['county']!=c['code']: continue
        mine=P.sites_of(it['location']); dev=P.developers_of(it['developer'])
        for x in cs:
            sec=[y for m in mine for y in x['sites'] if m[0].endswith(y[0]) or y[0].endswith(m[0])]; own=P.same_owner(dev,x['owner'])
            if (sec and x['dist']==it['district'] and x['date']>='2025-06') or (own and x['date']>=str(it['date'])[:7]):
                print('NEAR',it['developer'],it['location'][:22],it['date'],it['status'],'<>',x['name'],x['owner'],x['dist'],x['date'],x['street'][:16],sec[:2] or x['sites'][:2])
print(no,latest); import random; random.seed(1); print(*random.sample(ex,12),sep='\n')
