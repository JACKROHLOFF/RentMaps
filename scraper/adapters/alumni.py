"""Alumni Management's paginated public catalog, including its small buildings.

Old leasing years and price ranges remain dated/undated references, never a
current unit quote. Every public layout is retained, including occupancy tiers.
"""
import re
from urllib.parse import urljoin
from extract import text_of
from ._portfolio import read, links, property_record

BASE = 'https://www.alumnimgt.net'

def property_urls():
    url = BASE+'/locations'
    seen, out = set(), []
    while url:
        if url in seen:
            raise ValueError('Alumni catalog pagination repeated')
        seen.add(url)
        body = read(url)
        out.extend(links(body, BASE, r'^/properties/'))
        next_page = re.search(r'<a\b[^>]*href="([^"]+)"[^>]*class="[^"]*w-pagination-next', body)
        url = urljoin(BASE+'/locations', next_page[1]) if next_page else None
    if not out:
        raise ValueError('Alumni catalog returned no properties')
    return list(dict.fromkeys(out))

def parse_property(url, body):
    text = text_of(body)
    name = re.search(r'<h1\b[^>]*>(.*?)</h1>', body, re.S)
    name = text_of(name[1]).strip() if name else None
    address = re.search(r'<h2\b[^>]*>(.*?)</h2>', body, re.S)
    if not address:
        raise ValueError('Alumni property header missing: '+url)
    address = text_of(address[1]).strip()
    # The Christopher header has an operator typo (131-1137). Its own
    # public map link explicitly names 1137 W 27th St; use that evidence.
    if address.startswith('131-1137'):
        if not re.search(r'maps/place/1137\+W\+27th\+St', body):
            raise ValueError('Christopher address needs explicit map evidence')
        address = address.replace('131-1137', '1137', 1)
    row = property_record('alumni','Alumni Management',url,body,address,name,text)
    if not row:
        return []
    segment = body.split('About This Location',1)[-1].split('Resident Managers',1)[0]
    labels = [text_of(v).strip() for v in re.findall(r'class="w-dyn-item"><div>(.*?)</div>',segment,re.S)]
    prices = [text_of(v).strip() for v in re.findall(r'class="card-price-text">(.*?)</div>',segment,re.S)]
    if not labels or len(labels)!=len(prices):
        raise ValueError('Alumni layout/price columns changed: '+url)
    out=[]
    for i,(label,price) in enumerate(zip(labels,prices)):
        r=dict(row, sourceId=row['sourceId']+':'+str(i), recordType='floorplan', unitSpecs=label)
        bm=re.search(r'(\d+)\s*Bed',label,re.I)
        r['beds']=int(bm[1]) if bm else 0 if re.search(r'studio|single',label,re.I) else None
        bath=re.search(r'(\d+(?:\s+1/2)?)\s*Bath',label,re.I)
        r['baths']=float(bath[1].replace(' 1/2','.5')) if bath else None
        amounts=[float(v.replace(',','')) for v in re.findall(r'[\d,]+',price)]
        r['sourcePriceReferences']=[{'kind':'Published layout price; effective date unconfirmed',
            'amount':amounts[0], 'high':amounts[-1], 'basis':'unit', 'period':'month',
            'sourceUrl':url,'sourceName':'Alumni Management public property catalog',
            'note':'Published for '+label+'. Leasing-year text may be old; confirm current price and vacancy.'}] if amounts else []
        # Do not treat the entire building's text as the occupancy of this layout.
        r['description']='Layout: '+label+'.\n'+text.split('Description',1)[-1][:5000]
        r['availableText']='Published layout · current price and availability unconfirmed'
        out.append(r)
    return out

def harvest(log=print):
    out=[]
    for url in property_urls():
        rows=parse_property(url,read(url));out.extend(rows)
        log('  alumni:',url.rsplit('/',1)[-1],len(rows),'layouts')
    return out
