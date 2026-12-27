"""University Park Housing public Buildium listings. Never reads private tenant pages."""
import sys,os,re,html,urllib.parse
sys.path.insert(0,os.path.dirname(__file__))
from net import fetch
from extract import text_of,parse_date,find_tours
from _common import record,locate,in_zone
BASE='https://uph.managebuilding.com'
def harvest(log=print):
    s,b,_=fetch(BASE+'/Resident/public/rentals',cache_hours=6)
    if s!=200:raise RuntimeError('UPH HTTP '+str(s))
    out=[]
    cards=re.findall(r'<a\s+class="featured-listing[^\"]*"(.*?)</a>',b,re.S)
    for card in cards:
        attrs=dict(re.findall(r'([\w-]+)="([^\"]*)"',card))
        url=urllib.parse.urljoin(BASE,attrs.get('href',''))
        label=re.search(r'class="featured-listing__title[^\"]*"[^>]*>(.*?)</',card,re.S)
        if not label:
            label=re.search(r'<img[^>]+alt="([^\"]+)"',card)
        address=html.unescape(text_of(label.group(1))).strip()+', Los Angeles, CA 90007' if label else None
        if not address:continue
        lat,lng,how=locate(address)
        if not in_zone(lat,lng):continue
        st,page,_=fetch(url,cache_hours=6)
        if st!=200:continue
        t=text_of(page); start=t.find('$');end=t.find('Request information',start); desc=t[start:end] if start>=0 else t
        amt=float(attrs.get('data-rent') or 0) or None
        beds=int(attrs['data-bedrooms']) if attrs.get('data-bedrooms') else None
        baths=float(attrs['data-bathrooms']) if attrs.get('data-bathrooms') else None
        av=re.search(r'Available\s+(\d{1,2}/\d{1,2}/\d{4})',t)
        img=[urllib.parse.urljoin(BASE,html.unescape(u)) for u in re.findall(r'<img[^>]+src="([^\"]+)"',page) if 'fileName=' in u and 'logo' not in u]
        out.append(record(source='buildium',sourceId=url.rsplit('/',1)[-1],operator='University Park Housing',propertyName='University Park Housing',
            url=url,applyUrl=BASE+'/Resident/rental-application/new',address=address,lat=lat,lng=lng,rent=amt,priceBasis='unit',beds=beds,baths=baths,
            sqft=float(attrs.get('data-square-feet') or 0) or None,description=desc,rawText=desc,
            photos=list(dict.fromkeys(img))[:12],floorplanImages=[],tours=find_tours(page),headline=address.split(',')[0],
            available=parse_date(av.group(1)) if av else None,availableText=av.group(0) if av else 'Confirm availability',geocodeMethod=how))
    log(f'  buildium: {len(out)} in-zone listings with posted rent')
    return out
