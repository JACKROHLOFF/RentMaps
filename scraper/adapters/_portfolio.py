"""Public property catalogs: discover landlords' buildings even without a vacancy.

These records establish rental use only. They never invent a rentable unit, a
bedroom count, a current price, or a vacancy from a building's marketing page.
"""
import html
import re
from urllib.parse import urljoin, urlparse
from net import fetch
from extract import text_of, find_tours
from ._common import record, locate, in_zone
from address import match_parcel

ADDRESS = re.compile(r'\b\d{2,5}(?:[ \t]*[-–][ \t]*\d{1,5})?(?:[ \t]+1/[24])?[ \t]+(?:[NSEW]\.?[ \t]+)?(?:[A-Za-z0-9]+\.?[ \t]+){1,4}?(?:Street|St|Avenue|Ave|Av|Place|Pl|Boulevard|Blvd|Drive|Dr|Road|Rd)\b\.?', re.I)

def read(url):
    status, body, _ = fetch(url, cache_hours=6, timeout=40)
    if status != 200:
        raise RuntimeError('Property catalog HTTP %s: %s' % (status, url))
    return body

def links(body, base, pattern):
    return list(dict.fromkeys(urljoin(base, html.unescape(u)) for u in
        re.findall(r'href=["\x27]([^"\x27]+)', body) if re.search(pattern, html.unescape(u))))

def sitemap(base, pattern):
    body = read(base+'/sitemap.xml')
    return list(dict.fromkeys(html.unescape(u) for u in re.findall(r'<loc>(.*?)</loc>', body)
        if re.search(pattern, u)))

def images(body):
    urls = re.findall(r'<img\b[^>]*?\s(?:src|data-src)=["\x27]([^"\x27]+)', body, re.I)
    return list(dict.fromkeys(html.unescape(u) for u in urls if u.startswith('https://')
        and not re.search(r'logo|icon|favicon|transparent|powered-by|/static/', u, re.I)))[:12]

def property_record(source, operator, url, body, address=None, name=None, text=None):
    text = text if text is not None else text_of(body)
    if not address:
        # Some operator templates accidentally replace part of an address with
        # their phone number. Never turn the remaining seven digits into a pin.
        address_text=re.sub(r'\(?\d{3}\)?[ .-]+\d{3}[ .-]+\d{4}', '', text)
        match = ADDRESS.search(address_text)
        if not match:
            raise ValueError('No property address: '+url)
        address = match[0]
    # City is explicit in every supported catalog; do not geocode out-of-area
    # portfolios as Los Angeles properties just because the landlord serves USC.
    if not re.search(r'Los Angeles', text+' '+address, re.I) and not match_parcel(address):
        raise ValueError('Property city is not established: '+url)
    if 'los angeles' not in address.lower():
        address = address.rstrip(' .')+', Los Angeles, CA'
    lat, lng, how = locate(address)
    if lat is None:
        raise ValueError('Property address could not be located: '+address)
    if not in_zone(lat, lng):
        return None
    return record(source=source, sourceId=urlparse(url).path.strip('/'), operator=operator,
        propertyName=name or address.split(',')[0], url=url, address=address,
        buildingAddress=address, lat=lat, lng=lng, geocodeMethod=how,
        recordType='property', status='catalog', priceBasis='unit', rent=None,
        available=None, availableText='Rental property · contact landlord for units and availability',
        availabilityEvidence={'certainty':'unconfirmed', 'detail':'Operator property catalog; no specific vacant unit established'},
        headline=name or address.split(',')[0], description=text[:6000], rawText='',
        photos=images(body), tours=find_tours(body), skipOcr=True)
