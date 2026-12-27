"""Publish the facts-only dataset, plus a compact search index and lazy, versioned detail shards built from it.

`publish` runs after a refresh, while the adapters' full records are in memory. `build_index` needs only the
published files, so the server can recreate the index in a fresh clone."""
import collections, hashlib, json, os, shutil
from pathlib import Path
import facts

def listing_index(row):
    x=dict(row)
    for k in ['costInfo','features','leaseTerm']:x.pop(k,None)
    x['tours']=(row.get('tours') or [])[:1]
    x['estimate']={k:v for k,v in (row.get('estimate') or {}).items() if k in ['mid','low','high','beds']}
    if not row.get('estimate'):x.pop('estimate',None)
    x['occupancy']={k:v for k,v in (row.get('occupancy') or {}).items() if k not in ['evidence','conflicts']}
    x['locationEvidence']={k:v for k,v in (row.get('locationEvidence') or {}).items() if k in ['verifiedParcel','insidePatrolBoundary','method','mapSourceUrl']}
    x['priceReferences']=[{k:v for k,v in ref.items() if k in ['kind','amount','high','basis','period','observedOn','checkedAt','effectiveDate','validUntil','sourceUrl']} for ref in row.get('priceReferences',[])]
    x['detailShard']='l'+hashlib.sha1(str(row['id']).encode()).hexdigest()[:2]
    return x

def building_index(row):
    x={k:v for k,v in row.items() if k in ['id','apn','address','lat','lng','kind','units','yearBuilt','walkMin','miles','listingIds','names','operators']}
    x['safety']={'flag':(row.get('safety') or {}).get('flag','unknown')}
    x['estimate']={k:v for k,v in (row.get('estimate') or {}).items() if k in ['mid','low','high','beds']}
    x['detailShard']='b'+hashlib.sha1(str(row['id']).encode()).hexdigest()[:2]
    return x

def atomic(path,value):
    tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(value,separators=(',',':'),ensure_ascii=False));os.replace(tmp,path)

def publish(out, rows, buildings, generated):
    from housing_configurations.catalog import build_catalog
    out=Path(out)
    catalog=build_catalog(rows,generated)
    listings=[facts.listing(r) for r in rows];buildings=[facts.building(b) for b in buildings]
    atomic(out/'configurations.json',facts.catalog(catalog,listings))
    atomic(out/'buildings.json',dict(generated=generated,buildings=buildings))
    atomic(out/'listings.json',dict(generated=generated,listings=listings))
    return build_index(out)

def build_index(out):
    out=Path(out)
    data=json.loads((out/'listings.json').read_text());listings,generated=data['listings'],data['generated']
    buildings=json.loads((out/'buildings.json').read_text())['buildings']
    catalog=json.loads((out/'configurations.json').read_text())
    version=hashlib.sha1(generated.encode()).hexdigest()[:12]
    root=out/'web'/version;root.mkdir(parents=True,exist_ok=True)
    shards=collections.defaultdict(dict)
    ls=[listing_index(r) for r in listings];bs=[building_index(r) for r in buildings]
    texts=[];text_ids={}
    for row,index in zip(listings,ls):
        prose=' '.join((row.get('features') or [])+[row.get('leaseTerm') or '']).lower()
        if prose not in text_ids:text_ids[prose]=len(texts);texts.append(prose)
        index['searchId']=text_ids[prose]
    for rows,indices in [(listings,ls),(buildings,bs)]:
        for row,index in zip(rows,indices):shards[index['detailShard']][row['id']]=row
    for name,data in shards.items():atomic(root/(name+'.json'),data)
    # Compact utility facts for the price capsule: named included services and a documented monthly utility charge.
    util={}
    for o in catalog.get('offers',[]):
        c=o.get('costs') or {};u={}
        if c.get('includedUtilities'):u['inc']=sorted(set(c['includedUtilities']))
        fee=next((ch for ch in c.get('charges',[]) if ch.get('id')=='utilities' and ch.get('period')=='month' and ch.get('lowCents')),None)
        if fee:u['fee']=dict(c=fee['lowCents'],b=fee.get('basis') or 'person')
        if u:util[o['id']]=u
    for x in ls:
        if x['id'] in util:x['util']=util[x['id']]
    atomic(out/'search.json',dict(generated=generated,detailBase='data/web/'+version+'/',searchTexts=texts,listings=ls,buildings=bs))
    # Two generations let open tabs finish fetching details during a refresh.
    old=sorted((out/'web').iterdir(),key=lambda p:p.stat().st_mtime,reverse=True)
    for folder in old[2:]:
        if folder.is_dir():shutil.rmtree(folder)
    return out/'search.json'

if __name__=='__main__':
    path=build_index(Path(__file__).parent/'public'/'data')
    print('Built search index:',path.stat().st_size,'bytes')
