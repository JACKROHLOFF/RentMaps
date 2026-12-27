"""Sourced USC building pins and 2026-27 costs, independent of tax parcels."""
import json, os
from urllib.parse import urlparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def details():
    with open(os.path.join(ROOT, 'data', 'usc_housing_details.json')) as f:
        return json.load(f)

def property_key(row):
    if row.get('source') == 'usc_housing':
        return 'usc:' + row['sourceId'].split(':')[0]
    return row.get('apn') or 'geo:%s,%s' % (round(row['lat'], 4), round(row['lng'], 4))

def enrich(rows):
    data = details()
    for r in rows:
        if r.get('source') != 'usc_housing': continue
        entry = data['buildings'].get(r['sourceId'].split(':')[0])
        if not entry: continue
        r.setdefault('mapLocation', {'lat':entry['lat'], 'lng':entry['lng'],
            'method':entry.get('locationMethod', 'official-usc-building-pin'),
            'sourceUrl':entry['locationSourceUrl'], 'checkedOn':entry['locationCheckedOn']})
        r['costInfo'] = {'academicYear':'2026-2027', 'checkedOn':data['researchedOn'],
            'utilities':{'included':['electricity','gas','water','digital cable TV','high-speed WiFi'], 'sourceUrl':data['utilitiesSourceUrl']},
            'fees':{'application':65, 'confirmationPayment':800, 'springSummerConfirmationPayment':400,
                    'confirmationCreditedOnContractFulfillment':True, 'sourceUrl':data['feesSourceUrl']},
            'mealPlan':{'category':entry['mealPlanCategory'], 'cardinalPerSemester':4219,
                        'flex120PerSemester':2074, 'sourceUrl':data['mealPlanSourceUrl']},
            'laundry':'Shared laundry available; per-use price not verified.',
            'parking':'Separate, optional; building/permit price varies.'}
        if entry.get('availabilityNote'): r['availabilityNote'] = entry['availabilityNote']
        r.pop('estimate', None)
    return rows

def apply_map_location(row):
    pin = row.get('mapLocation') or {}
    if row.get('source') != 'usc_housing' or pin.get('lat') is None or pin.get('lng') is None: return
    if urlparse(pin.get('sourceUrl', '')).hostname not in ('housing.usc.edu','portal.assessor.lacounty.gov'): return
    row['lat'], row['lng'] = pin['lat'], pin['lng']
    evidence = row.setdefault('locationEvidence', {})
    evidence['parcelMatchMethod'] = evidence.get('method')
    evidence['method'] = pin['method']
    evidence['label'] = 'Official USC building map pin' if pin['method']=='official-usc-building-pin' else 'County parcel center for University Gateway'
    evidence['mapSourceUrl'] = pin['sourceUrl']; evidence['mapCheckedOn'] = pin['checkedOn']

def supplemental_catalog(record):
    data = details(); entry = data['buildings']['university-gateway']; c = entry['catalog']
    return record(source='usc_housing', sourceId=c['sourceId'], operator='USC Housing',
        propertyName=entry['name'], url=entry['url'], address=entry['address'], lat=entry['lat'], lng=entry['lng'],
        rent=None, beds=c['beds'], baths=c['baths'], isRoom=True, roomType='shared', priceBasis='person',
        status='catalog', recordType='university', unitSpecs=c['roomType']+' · '+c['roomCode'],
        catalogRate={'amount':c['amount'],'period':c['period'],'basis':'person','academicYear':c['academicYear'],'sourceUrl':entry['url']},
        catalogSpaces=c['spaces'], catalogCapacity=c['capacity'], furnished=True, utilitiesIncluded=True,
        headline=entry['name']+' · '+c['roomType'], leaseTerm=c['academicYear'],
        contractStart=c['contractStart'], contractEnd=c['contractEnd'],
        availableText='Room-type catalog · allocation through USC Housing', sourceCheckedOn=data['researchedOn'],
        description='USC master-leased spaces at privately owned University Gateway. Official 2026-2027 rate: $7,200 per person per semester. Two bedrooms, four people, two bathrooms. All utilities and upgraded WiFi included. Required meal plan and optional parking cost extra. Contract August 19, 2026–May 12, 2027. 472 catalog spaces; not live vacancies.')
