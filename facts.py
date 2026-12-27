"""Facts-only publishing. Everything written to public/data passes through here.

Adapters read a landlord's page to work out facts (rent, beds, whether laundry is in the unit). The page's own
wording, photos and floor-plan images are never published: records keep an approved list of fields plus a link to
the original listing. Anything not named below is dropped, so a new scraped field stays private until it is added.
"""
import copy, re

LISTING_FIELDS = """id source sourceId operator propertyName url applyUrl address buildingAddress buildingId lat lng apn
parcelApns miles walkMin inZone beds baths sqft isRoom roomType unitNumber rent basePrice rentText priceBasis
priceBasisUnconfirmed priceExpired priceFacts priceReferences estimate catalogRate catalogCapacity catalogSpaces
publishedRate floorplanPricing costInfo unitSpecs headline available availableText availabilityNote status recordType
furnished utilitiesIncluded affordable leaseTerm locationEvidence mapLocation occupancy sharingDetails checkedAt stale
amenityFlags features hasFloorplan photoCount planCount tours""".split()
BUILDING_FIELDS = """id apn address lat lng zip kind use units yearBuilt sqft assessorBedrooms assessorBaths walkMin miles
safety listingIds names operators estimate""".split()

# Words worth searching for, recorded as our own short labels rather than the landlord's sentences.
FEATURES = [('pool', r'\bpool\b'), ('gym', r'\bgym\b|fitness (?:center|room)'), ('rooftop', r'\broof ?top\b|roof deck'),
    ('balcony', r'\bbalcon(?:y|ies)\b'), ('patio', r'\bpatio\b'), ('elevator', r'\belevator\b'), ('dishwasher', r'\bdishwasher\b'),
    ('air conditioning', r'\bair condition|\bcentral air\b|\ba/c\b|\bAC\b'), ('study room', r'\bstudy (?:room|lounge|area)s?\b'),
    ('gated', r'\bgated\b'), ('smart lock', r'\bsmart locks?\b'), ('hardwood floors', r'\bhardwood\b'),
    ('private bathroom', r'\bprivate bath(?:room)?s?\b|\ben[- ]?suite\b'), ('bike storage', r'\bbike (?:storage|racks?|parking)\b')]
CONTACT = re.compile(r'[\w.+-]+@[\w-]+\.\w{2,}|\(?\b\d{3}\)?[ .-]?\d{3}[ .-]\d{4}\b')


def amenity_flags(row, text):
    def hit(pattern): return bool(re.search(pattern, text))
    return dict(furnished=row.get('furnished') is True or (hit(r'\bfurnished\b') and not hit(r'\bunfurnished\b')),
        parking=bool(row.get('parking')) or hit(r'\bparking\b|\bgarage\b'),
        laundry=hit(r'in[- ]unit (?:washer|laundry)|washer/dryer in|w/d in|in-unit w/d|washer and dryer \(in|in-unit laundry|washer & dryer in unit') or bool(re.search(r'in[- ]unit', str(row.get('laundry', '')).lower())),
        pets=(hit(r'pets? (?:ok|allowed|friendly|welcome)|cats? ok|dogs? ok') or bool(re.search(r'yes|allowed|ok', str(row.get('pets', '')), re.I))) and not hit(r'no pets'),
        utilities=row.get('utilitiesIncluded') is True or hit(r'utilities included|all utilities|utilities incl'))


def source_text(row):
    amenities = [a if isinstance(a, str) else '' for a in row.get('amenities') or []]
    parts = [row.get(k) for k in ('propertyName', 'operator', 'address', 'headline', 'unitSpecs')] + amenities + [row.get('description'), row.get('leaseTerm')]
    return ' '.join(str(p or '') for p in parts)


def label(row):
    """Names, addresses and room numbers stay. Promotional headlines become the property name."""
    text = row.get('headline') or ''
    if row.get('source') in ('hive', 'shusc') or '!' in text or '$' in text or len(text) > 140 or CONTACT.search(text):
        return row.get('propertyName') or (row.get('address') or '').split(',')[0]
    return text


def specs(row):
    text = row.get('unitSpecs') or ''
    if row.get('source') != 'hive' and '!' not in text: return text
    beds, baths = row.get('beds'), row.get('baths')
    return ' / '.join(p for p in ('Studio' if beds == 0 else f'{beds} bd' if beds else '', f'{baths:g} ba' if baths else '') if p)


def listing(row):
    if 'amenityFlags' in row and 'description' not in row: return {k: row[k] for k in LISTING_FIELDS if k in row}  # already facts
    out = {k: copy.deepcopy(row[k]) for k in LISTING_FIELDS if row.get(k) is not None or k in ('rent', 'beds', 'baths', 'available')and k in row}
    text = source_text(row)
    out.update(headline=label(row), unitSpecs=specs(row), amenityFlags=amenity_flags(row, text.lower()),
        features=[name for name, pattern in FEATURES if re.search(pattern, text, 0 if name == 'air conditioning' else re.I)],
        hasFloorplan=bool(row.get('floorplanImages')), photoCount=len(row.get('photos') or []), planCount=len(row.get('floorplanImages') or []),
        tours=[dict(type=t.get('type') or 'Tour', url=t['url']) for t in row.get('tours') or [] if re.match(r'https?://', str(t.get('url')))])
    if CONTACT.search(out.get('rentText') or ''): out['rentText'] = 'Not posted'
    if out.get('occupancy'): out['occupancy'].pop('quotes', None)
    for item in (out.get('sharingDetails') or {}).get('evidence', []): item.pop('quote', None)
    return out


def building(row):
    return {k: row[k] for k in BUILDING_FIELDS if row.get(k) is not None}


def catalog(data, rows):
    """Room-plan catalog: same facts, with listing names cleaned and floor-plan image links removed."""
    by_id = {r['id']: r for r in rows}
    for offer in data['offers']:
        row = by_id[offer['id']]
        offer.update(headline=row.get('headline'), unitSpecs=row.get('unitSpecs'), priceText=row.get('rentText'))
        if offer.get('floorplanEvidence'): offer['floorplanEvidence']['sourceUrls'] = []
    return data
