"""Official USC room-type/rate catalog. These are not advertised vacant units.
Rates retain their actual per-person semester/month period; no monthly conversion.
"""
import os,sys,re,html
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,os.path.dirname(__file__))
from net import fetch
from extract import text_of
from _common import record,locate,in_zone
BASE='https://housing.usc.edu'
SEED=BASE+'/index.php/buildings/century/'
def harvest(log=print):
    st,seed,_=fetch(SEED,cache_hours=24)
    if st!=200:raise RuntimeError('USC catalog HTTP '+str(st))
    urls=sorted(set(re.findall(r"href=['\"](https://housing\.usc\.edu/index\.php/buildings/[a-z0-9-]+/)",seed)))
    def one(url):
        status,b,_=fetch(url,cache_hours=24)
        if status!=200:return []
        am=re.search(r'class="building-address"[^>]*>(.*?)</div>',b,re.S)
        nm=re.search(r'<h1[^>]*class="building-title"[^>]*>(.*?)</h1>',b,re.S)
        table=re.search(r'<table class="building-rooms-table hidden-phone"[^>]*>(.*?)</table>',b,re.S)
        if not(am and nm and table):return []
        address=re.sub(r'\s+',' ',text_of(am.group(1))).strip(); name=re.sub(r'\s*\([^)]*\)','',text_of(nm.group(1))).strip()
        map_match=re.search(r'data-mapurl="([^"]+)"',b)
        pin=re.search(r'\|(-?\d+\.\d+),(-?\d+\.\d+)',html.unescape(map_match.group(1))) if map_match else None
        lat,lng,how=(float(pin[1]),float(pin[2]),'official-usc-building-pin') if pin else locate(address)
        if not in_zone(lat,lng):return []
        year=re.search(r'(20\d\d-20\d\d)\s+Rate',table.group(1)); year=year.group(1) if year else 'Year not specified'
        photos=list(dict.fromkeys(re.findall(r'(https://housing\.usc\.edu/wp-content/uploads/[^\"\s<>]+\.(?:jpg|png|jpeg))',b)))
        menu=re.search(r"<ul class=['\"]floorplan-menu['\"]>(.*?)</ul>",b,re.S)
        plans=[]
        if menu:
            for image,label in re.findall(r"rel=['\"]([^'\"]+)['\"]>(.*?)</a>",menu.group(1),re.S):
                label=text_of(label);bm=re.match(r'(\d+)\s*BEDROOM',label,re.I)
                plans.append((int(bm.group(1)) if bm else None,image))
        out=[]
        for tr in re.findall(r'<tr[^>]*>(.*?)</tr>',table.group(1),re.S):
            cells=[re.sub(r'\s+',' ',text_of(td)).strip() for td in re.findall(r'<td[^>]*>(.*?)</td>',tr,re.S)]
            if len(cells)<5:continue
            spaces,kind,code,occupancy,rate=cells[:5];m=re.search(r'\$([\d,]+)',rate)
            if not m:continue
            period='semester' if 'semester' in rate.lower() else 'month' if 'month' in rate.lower() else 'contract'
            amt=int(m.group(1).replace(',',''));bm=re.search(r'(\d+)B',code);beds=int(bm.group(1)) if bm else 0 if 'studio' in kind.lower() else None
            pm=re.search(r'(\d+)P',code); capacity=int(pm.group(1)) if pm else None
            out.append(record(source='usc_housing',sourceId=url.rstrip('/').rsplit('/',1)[-1]+':'+code,operator='USC Housing',propertyName=name,
                url=url,address=address,lat=lat,lng=lng,rent=None,beds=beds,baths=None,isRoom=True,roomType='shared' if occupancy.lower().startswith(('two','three','four')) else 'private',
                priceBasis='person',status='catalog',recordType='university',catalogRate={'amount':amt,'period':period,'basis':'person','academicYear':year,'sourceUrl':url},
                unitSpecs=kind+' · '+code,availableText='Room-type catalog · allocation through USC Housing',
                headline=name+' · '+kind,description=f'{year} official USC Housing catalog. {occupancy} room occupancy; {rate} per person. {spaces} catalog spaces of this room type. This is not a live vacancy count.',
                leaseTerm=year,photos=[p for p in photos if p not in [v for _,v in plans]][:8],floorplanImages=[u for n,u in plans if n==beds],floorplanCaveat='USC typical room-type plan; actual assigned layout may differ',tours=[],furnished=True,utilitiesIncluded=True,
                catalogSpaces=int(spaces.replace(',','')) if spaces.replace(',','').isdigit() else None,
                catalogCapacity=capacity,geocodeMethod=how,
                **({'mapLocation':{'lat':lat,'lng':lng,'method':how,'sourceUrl':url,'checkedOn':__import__('datetime').date.today().isoformat()}} if pin else {})))
        return out
    rows=[]
    with ThreadPoolExecutor(4) as pool:
        for batch in pool.map(one,urls):rows.extend(batch)
    from usc_details import supplemental_catalog, enrich
    rows.append(supplemental_catalog(record)); enrich(rows)
    log(f'  usc_housing: {len(rows)} official room types across {len(set(r["propertyName"] for r in rows))} buildings; catalog, not vacancies')
    return rows
