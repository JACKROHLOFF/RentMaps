"""The Hive's public floor-plan catalog, with no invented live availability or rent."""
import os,sys,re,html
sys.path.insert(0,os.path.dirname(__file__))
from net import fetch
from extract import text_of,find_tours
from _common import record,locate,in_zone
URL='https://www.thehiveellendale.com/floor-plans/'
def harvest(log=print):
    s,b,_=fetch(URL,cache_hours=6)
    if s!=200:raise RuntimeError('Hive HTTP '+str(s))
    address='2652 Ellendale Place, Los Angeles, CA 90007';lat,lng,how=locate(address)
    if not in_zone(lat,lng):return []
    out=[];seen=set()
    for m in re.finditer(r'<img[^>]+src="([^\"]+)"[^>]+alt="([^\"]+)_floor_plan"',b):
        image,name=m.groups()
        if name in seen:continue
        seen.add(name)
        tail=text_of(b[m.end():m.end()+3500]);bm=re.search(r'(\d+)\s*Bed\s*\|\s*([\d.]+)\s*Bath',tail)
        if not bm:continue
        sm=re.search(r'([\d,]+)\s*Sq.Ft',tail)
        out.append(record(source='hive',sourceId=re.sub(r'\W+','-',name).lower(),operator='The Hive Ellendale',propertyName='The Hive Ellendale',
            url=URL,address=address,buildingAddress='2656 Ellendale Place, Los Angeles, CA 90007',lat=lat,lng=lng,beds=int(bm.group(1)),baths=float(bm.group(2)),
            sqft=int(sm.group(1).replace(',','')) if sm else None,rent=None,priceBasis='unit',recordType='floorplan',
            availableText='Public floor-plan catalog; call for pricing and availability',unitSpecs=name,headline=name,
            description='Public operator floor-plan catalog. '+name+'. Call for details; individual unit availability and pricing are not published.',
            photos=[],floorplanImages=[image],tours=find_tours(b),geocodeMethod=how))
    log(f'  hive: {len(out)} public floor plans; rents not posted')
    return out
