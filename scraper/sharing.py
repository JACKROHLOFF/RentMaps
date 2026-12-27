"""Source-scoped sharing facts. Unknown is distinct from an estimated capacity."""
import re,datetime,json
from pathlib import Path

def reviewed_evidence(row):
    path=Path(__file__).resolve().parents[1]/'data/sharing_evidence.json'
    if not path.exists():return None
    return json.loads(path.read_text()).get(row.get('source','')+'|'+str(row.get('sourceId','')))

def details(row):
    basis=row.get('priceBasis')
    room=bool(row.get('isRoom'));kind=row.get('roomType')
    text=' '.join(str(row.get(k) or '') for k in ('headline','unitSpecs','description'))
    offered=' '.join(str(row.get(k) or '') for k in ('headline','unitSpecs'))
    if not kind and re.search(r'\bprivate (?:furnished )?(?:bed)?room\b',offered,re.I):kind='private'
    evidence=[];issues=[];per_room=None;unit_max=None;arrangement=None
    source={'sourceUrl':row.get('url'),'checkedAt':row.get('checkedAt')}
    def fact(kind,quote):evidence.append(dict(source,kind=kind,quote=quote))
    scope='property' if row.get('recordType')=='property' else 'university_assignment' if row.get('catalogRate') else 'bed' if basis in ('person','bed') else 'room' if room else 'unit'
    fp=row.get('floorplanPricing') or {};reviewed=reviewed_evidence(row)
    if reviewed and scope in ('room','bed'):
        per_room=reviewed['peoplePerBedroom'];kind=reviewed.get('roomType',kind)
        evidence.append(dict(reviewed,kind='reviewed_public_room_description'))
    elif fp.get('occupantsPerRoom') in (1,2):
        per_room=fp['occupantsPerRoom'];fact('published_room_rate_schedule',str(fp))
        if row.get('beds') is not None:unit_max=row['beds']*per_room;arrangement=[per_room]*row['beds']
    elif scope in ('bed','room') and kind=='private':
        per_room=1;fact('marketed_private_room',row.get('headline') or row.get('unitSpecs') or 'Private room offering')
    else:
        m=re.search(r'\b([123])\s*(?:people|persons|residents|occupants|students)\s*(?:per|in each)\s*(?:bed)?room\b',text,re.I)
        if m:per_room=int(m[1]);fact('explicit_people_per_room',m[0])
        elif re.search(r'\b(?:double[- ]occupancy|dual[- ]occupancy|two people per bedroom|2 people per bedroom)\b',text,re.I) and scope in ('bed','room'):
            per_room=2;fact('explicit_shared_room',re.search(r'\b(?:double[- ]occupancy|dual[- ]occupancy|two people per bedroom|2 people per bedroom)\b',text,re.I)[0])
    if row.get('catalogRate'):
        code=row.get('sourceId','').split(':')[-1]
        m=re.match(r'(\d+)B(\d+)P',code)
        if m:
            bedrooms,people=map(int,m.groups());unit_max=people
            if bedrooms<=people<=bedrooms*2:arrangement=[1]*(bedrooms*2-people)+[2]*(people-bedrooms)
            fact('official_usc_configuration_code',code)
    o=row.get('occupancy') or {}
    if o.get('conflicts'):issues.extend(o['conflicts'])
    if scope=='property':
        per_room=None;unit_max=None;arrangement=None
        issues.append('Property catalog does not identify a specific rentable unit or room')
    elif unit_max is None and o.get('confidence')=='stated' and not o.get('conflicts'):
        # Keep the legacy parser's assertion separately; it may refer to a
        # building/compound. It is not promoted to verified unit capacity.
        issues.append('Legacy stated capacity needs unit-specific source review')
    if row.get('priceBasisUnconfirmed'):issues.append('Price basis unconfirmed; no sharing calculation supported')
    price_people=1 if basis in ('bed','person') or room and kind=='private' else None
    if room and kind=='shared' and basis=='room':price_people=per_room
    if scope=='property' or row.get('priceBasisUnconfirmed') or row.get('priceExpired'):price_people=None
    return {'schemaVersion':1,'offeringScope':scope,'priceBasis':basis,'bedroomsInUnit':row.get('beds'),
        'roomType':kind if room or fp else None,'peopleSharingOfferedBedroom':per_room,
        'peopleCoveredByQuotedPrice':price_people,'unitResidentCount':None,
        'unitMaximumFromExplicitConfiguration':unit_max,'bedroomOccupancyPattern':arrangement,
        'patternRoomAssignment':'unspecified' if arrangement else None,
        'availability':'unconfirmed' if row.get('recordType') in ('property','floorplan','university') else (row.get('availabilityEvidence') or {}).get('certainty','operator_advertised_not_independently_confirmed'),
        'legacyCapacityEstimate':o.get('real'),'legacyCapacityConfidence':o.get('confidence'),
        'sharingRequiresLandlordConfirmation':not bool(arrangement or per_room),
        'evidence':evidence,'issues':issues,
        'note':'Bedrooms, residents, and people covered by rent are separate. A whole-unit quote does not establish who lives there. Capacity estimates are not legal occupancy approval.'}

def enrich(rows):
    for row in rows:
        text=row.get('description') or ''
        m=re.search(r'Only Available Until\s+(\d{1,2}/\d{1,2}/\d{4})',text,re.I)
        if m and datetime.datetime.strptime(m[1],'%m/%d/%Y').date()<datetime.date.today():
            row['priceExpired']=True
            amount=row.get('rent')
            if amount:
                ref={'kind':'Expired advertised offer','amount':amount,'basis':row.get('priceBasis'),'period':'month','sourceUrl':row.get('url'),'validUntil':datetime.datetime.strptime(m[1],'%m/%d/%Y').date().isoformat(),'note':'The source explicitly limits this offer to a past date. Confirm a current quote.'}
                for key in ('sourcePriceReferences','priceReferences'):
                    row.setdefault(key,[])
                    if not any(r.get('kind')==ref['kind'] for r in row[key]):row[key].append(ref)
            row['rent']=None;row.pop('estimate',None);row['recordType']='floorplan'
            row['available']=None;row['availableText']='Prior offer expired; current availability unconfirmed'
            row['availabilityEvidence']={'certainty':'unconfirmed','detail':'Explicit source offer end date is in the past'}
        row['sharingDetails']=details(row)
    from quality import enrich_prices
    enrich_prices(rows)
