"""Evidence-backed location/sharing resolutions and explicit price contracts."""
import datetime, json, re
from pathlib import Path
try:
    from .address import parse
except ImportError:
    from address import parse

ROOT = Path(__file__).resolve().parents[1]
CAMS = 'https://arcgis.gis.lacounty.gov/arcgis/rest/services/DRP/GISNET_Public/MapServer/402'


def county_match(row, points):
    """An exact address point with a unique county AIN; never a nearest-neighbor match."""
    for address in (row.get('address'), row.get('buildingAddress')):
        address = (address or '').replace('¼','1/4').replace('½','1/2').replace('¾','3/4')
        key = parse(address)[:2]
        if not key[0]: continue
        candidates = points.get(key, [])
        # Honor a direction when both sources supply it.
        direction = re.search(r'^\s*\d+(?:\s+\d/\d)?\s+(west|east|north|south|w|e|n|s)\b', address or '', re.I)
        if direction:
            candidates = [p for p in candidates if not p['attributes'].get('PreDir') or p['attributes']['PreDir'][0].lower() == direction[1][0].lower()]
        ains = {str(p['attributes'].get('AIN') or '') for p in candidates} - {''}
        if len(ains) != 1: continue
        ain = next(iter(ains)); point = next(p for p in candidates if str(p['attributes'].get('AIN')) == ain); g = point.get('geometry') or {}
        if not (g.get('x') and g.get('y')): continue
        apn = ain[:4] + '-' + ain[4:7] + '-' + ain[7:] if len(ain) == 10 else None
        if not apn: continue
        row.update(apn=apn, parcelApns=[apn], lat=g['y'], lng=g['x'])
        row['locationEvidence'] = dict(method='county-address-point', label='Exact county address point with documented parcel ID',
            verifiedParcel=True, sourceUrl=CAMS, parcelAddress=point['attributes'].get('FullAddress'),
            matchedAddress=address, countySource=point['attributes'].get('Source'),
            sourceUpdatedAt=point['attributes'].get('UpdateDate'), checkedAt=point.get('fetchedAt'))
        return True
    return False


def address_index():
    path = ROOT / 'data/raw/cams-addresses.json'
    if not path.exists(): return {}
    doc = json.loads(path.read_text()); index = {}
    for p in doc.get('features', []):
        p['fetchedAt'] = doc.get('fetchedAt')
        a = p['attributes']; address = a.get('FullAddress') or ' '.join(str(a.get(k) or '') for k in ('Number', 'PreDir', 'StreetName', 'PostType'))
        # FullAddress has no comma before city/ZIP; use structured street fields.
        address = ' '.join(str(a.get(k) or '') for k in ('Number', 'PreDir', 'StreetName', 'PostType'))
        index.setdefault(parse(address)[:2], []).append(p)
    return index


def price_facts(row):
    rate = row.get('catalogRate') or row.get('publishedRate') or {}
    basis = rate.get('basis') or ('person' if row.get('catalogRate') or row.get('publishedRate') else row.get('priceBasis'))
    period = rate.get('billingPeriod') or rate.get('period') or 'month'
    kind = 'official_catalog' if row.get('catalogRate') else 'posted_starting' if row.get('publishedRate') else 'posted' if row.get('rent') is not None else 'estimate' if row.get('estimate') else 'unknown'
    amount = rate.get('amount', row.get('rent'))
    if kind == 'estimate': amount = row['estimate'].get('mid')
    observed = (row.get('sourceVerification') or {}).get('sourceFetchedAt') or row.get('checkedAt')
    if kind == 'estimate': observed = (row.get('estimate') or {}).get('generatedAt')
    effective = rate.get('effectiveDate') or row.get('priceEffectiveDate')
    return dict(amount=amount, basis='unconfirmed' if row.get('priceBasisUnconfirmed') else basis or 'unconfirmed',
        period=period, evidence=kind, observedAt=observed, effectiveDate=effective,
        academicYear=rate.get('academicYear'), sourceUrl=rate.get('sourceUrl') or row.get('url'),
        expired=bool(row.get('priceExpired')), includesUtilities=row.get('utilitiesIncluded'),
        completeness='rent_only_or_published_installment; additional_costs_require_evidence',
        note='Observation date is not the effective date. An estimate is not an advertised quote.')


UNRESOLVED_KIND = 'Advertised amount; unit/person basis unresolved'


def single_occupant(row):
    """A studio or 1-bed sold as a 'Private' option houses one resident, so its
    per-unit and per-person amounts are the same number; the basis is not ambiguous."""
    if row.get('isRoom') or row.get('beds') not in (0, 1): return False
    text = row.get('rentText') or ''
    return (str(row.get('sourceId', '')).endswith(':Private') or text.startswith('Private:')
            or bool(re.fullmatch(r'\$[\d.,]+/bed; space options: Private \$[\d.,]+', text)))


def resolve_single_occupant(row):
    row.pop('priceBasisUnconfirmed', None)
    for field in ('sourcePriceReferences', 'priceReferences'):
        refs = row.get(field) or []
        held = [v for v in refs if v.get('kind') == UNRESOLVED_KIND]
        if held and row.get('rent') is None: row['rent'] = held[0]['amount']
        if field in row: row[field] = [v for v in refs if v.get('kind') != UNRESOLVED_KIND]
    row['priceBasis'] = 'unit'
    o = row.get('occupancy')
    if o:
        o['advertisedPeople'] = 1
        o['real'] = dict(o.get('real') or {}, min=1, typical=1, max=1)
        if row.get('rent') is not None: o['pricePerPerson'] = dict(atMin=row['rent'], atTypical=row['rent'], atMax=row['rent'])
    s = row.get('sharingDetails')
    if s:
        s.update(priceBasis='unit', peopleCoveredByQuotedPrice=1, unitResidentCount=1, unitMaximumFromExplicitConfiguration=1)
        s['issues'] = [i for i in s.get('issues', []) if not i.startswith('Price basis unconfirmed')]
        if not any(e.get('kind') == 'single_occupant_private_option' for e in s.get('evidence', [])):
            s.setdefault('evidence', []).append(dict(kind='single_occupant_private_option', quote=row.get('rentText'),
                sourceUrl=row.get('url'), checkedAt=row.get('checkedAt')))


def enrich_prices(rows):
    for row in rows:
        if single_occupant(row): resolve_single_occupant(row)
        if row.get('catalogRate') and re.search(r'one family room occupancy',row.get('description',''),re.I):
            row['catalogRate']['basis']='family'
            row['priceBasis']='family'
        for field in ('sourcePriceReferences','priceReferences'):
            for ref in row.get(field,[]):
                if ref.get('kind') == 'Published property-wide rent range':
                    ref['basis']='unconfirmed'
                    ref['note']='Property marketing range may span room, bed, and whole-unit offerings; not a comparable unit quote'
        ambiguous = (row.get('priceBasis') == 'unit' and row.get('source') in ('entrata','standard','sightmap','apartments247')
            and not row.get('publishedRate') and not row.get('catalogRate') and not single_occupant(row)
            and not re.search(r'entire (?:unit|apartment)|whole unit',row.get('sourceId','')+' '+row.get('rentText',''),re.I))
        if ambiguous:
            row['priceBasisUnconfirmed'] = True
            if row.get('rent') is not None:
                ref = dict(amount=row['rent'], basis='unconfirmed',period='month',kind='Advertised amount; unit/person basis unresolved',
                    sourceUrl=row.get('url'),observedOn=row.get('checkedAt'),note='Excluded from numeric comparison until the price basis is established')
                for field in ('sourcePriceReferences','priceReferences'):
                    refs=row.setdefault(field,[])
                    if not any(v.get('kind')==ref['kind'] and v.get('amount')==ref['amount'] for v in refs): refs.append(ref)
                row['rent'] = None
            row.pop('estimate',None)
        row['priceFacts'] = price_facts(row)
