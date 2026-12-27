"""Build an additive, evidence-aware configuration catalog from saved public records.

Never use legacy occupancy.real or a bedroom-area heuristic as permission to share.
Never join rooms by parcel, building name, address, or price alone.
"""
import collections, copy, hashlib, itertools, json, math, re
from pathlib import Path
from . import SCHEMA_VERSION
from .pricing import cents
ROOT=Path(__file__).resolve().parents[1]
MAX_ROOMS=8
MAX_PEOPLE=12

def stable_id(value):return hashlib.sha256(value.encode()).hexdigest()[:20]
def evidence(row,kind,detail):
    return {'kind':kind,'sourceUrl':row.get('url'),'listingIds':[row['id']],
            'checkedAt':row.get('checkedAt'),'detail':detail}

def numeric_bedrooms(row):
    b=row.get('beds')
    if isinstance(b,int) and 0<=b<=MAX_ROOMS:return b
    if row.get('source')=='usc_housing':
        text=row.get('unitSpecs','').lower()
        for word,n in [('one',1),('two',2),('three',3),('four',4)]:
            if re.search(r'\b'+word+r'[- ]bedroom',text):return n
    return None

def room_policy(row,fact):
    text=row.get('description',''); fields=fact.get('fields',{})
    m=re.search(r'Occupancy:\s*(\d+)\s*tenant[s]?\s*max per room',text,re.I)
    maximum=int(m[1]) if m else None
    extra=fields.get('extraOccupantMonthlyAmounts') or []
    if not extra:
        m=re.search(r'\$(\d+)\s*per month additional tenant fee',text,re.I)
        if m:extra=[int(m[1])]
    if row.get('operator')=='Moo Housing' and extra:maximum=2
    if maximum and not 1<=maximum<=3:maximum=None
    return maximum, {'lowCents':cents(min(extra)),'highCents':cents(max(extra)),
                     'period':'month','basis':'additional_person_in_room',
                     'sourceUrl':fact.get('sourceUrl',row.get('url'))} if extra else None

def limits(row,beds):
    text=row.get('description','').split('Group housing page:')[0]
    # Multi-property/compound statements cannot constrain a particular unit.
    issues=[]
    if re.search(r'entire compound|across (?:the |all )?(?:units|properties)|room for 19',text,re.I):
        return None,[evidence(row,'scope_conflict','Capacity statement may describe a compound, not this apartment')]
    values=[]
    for p in [r'max(?:imum)?\s*occupancy\s*[:=]?\s*(\d+)',
              r'(\d+)\s*(?:people|persons|tenants)\s*maximum',
              r'(?:one|1) student per bedroom']:
        if p.endswith('bedroom'):
            if re.search(p,text,re.I) and beds:values.append(beds)
        else:values.extend(int(m[1]) for m in re.finditer(p,text,re.I))
    # City Park's explicit FAQ contains separate rules for two and three bedrooms.
    if beds:
        for m in re.finditer(r'(\d+)\s*bedroom apartment is\s*(\d+)\s*people',text,re.I):
            if int(m[1])==beds:values.append(int(m[2]))
    values=sorted(set(v for v in values if 1<=v<=24))
    if len(values)>1:issues.append(evidence(row,'conflicting_capacity','Different explicit occupancy limits: '+str(values)))
    return (min(values) if values else None),issues

def rent_quote(row):
    if row.get('priceBasisUnconfirmed'):
        return {'lowCents':None,'highCents':None,'period':'month','basis':'unconfirmed','evidence':'ambiguous_basis'}
    if row.get('publishedRate'):
        c=row['publishedRate'];q={'lowCents':cents(c['amount']),'highCents':cents(c['amount']),
                                'period':c.get('billingPeriod') or c['period'],'basis':c['basis'],'evidence':'posted_starting'}
        if c.get('billingPeriod'):
            q.update(billingKind='monthly_installment',billingSourceUrl=c.get('billingSourceUrl'))
        return q
    if row.get('catalogRate'):
        c=row['catalogRate'];return {'lowCents':cents(c['amount']),'highCents':cents(c['amount']),
                                     'period':c['period'],'basis':'person','evidence':'official_catalog'}
    amount=row.get('rent');kind='posted'
    if amount is None:
        e=row.get('estimate') or {};amount=e.get('mid');kind='model_estimate'
        low=e.get('low',amount);high=e.get('high',amount)
    else:low=high=amount
    # Some student marketing pages contain per-bed rates even in legacy unit rows.
    from scraper.quality import single_occupant
    ambiguous=(row.get('priceBasis')=='unit' and row.get('source') in ('entrata','standard','sightmap','apartments247')
               and not single_occupant(row) and not re.search(r'entire (?:unit|apartment)|whole unit',row.get('sourceId','')+' '+row.get('rentText',''),re.I))
    if ambiguous:kind='ambiguous_basis'
    return {'lowCents':cents(low) if amount is not None else None,'highCents':cents(high) if amount is not None else None,
            'period':'month','basis':row.get('priceBasis','unit'),'evidence':kind}

def cost_data(row,fact):
    fields=fact.get('fields',{});charges=[];unknown=['Unverified required charges or utility usage may remain']
    for key,name,treatment in [('applicationFeeAmounts','application','upfront_fee'),('securityDepositAmounts','security_deposit','refundable_deposit'),('endOfTermCleaningAmounts','end_of_term_cleaning','required_at_end')]:
        values=fields.get(key)
        if values:charges.append({'id':name,'lowCents':cents(min(values)),'highCents':cents(max(values)),
            'basis':'person' if key=='applicationFeeAmounts' else 'unknown','period':'once','treatment':treatment,
            'sourceUrl':fact['sourceUrl'],'conflict':len(values)>1})
    ut=fields.get('utilityTerms') or {}
    if ut.get('kind')=='flat_charge' and ut.get('basis')=='person' and ut.get('amounts'):
        a=ut['amounts'];charges.append({'id':'utilities','lowCents':cents(a[0]),'highCents':cents(a[0]),
            'doubleOccupancyCents':cents(a[1]) if ut.get('doubleOccupancyDiscountMentioned') and len(a)>1 else None,
            'basis':'person','period':'month','treatment':'required_recurring','sourceUrl':fact['sourceUrl']})
    if ut.get('kind')=='included_allowance_with_overage':unknown.append('Utility allowance overage and assessment basis require confirmation')
    if fields.get('internetTerms'):unknown.append('Internet inclusion/assessment basis needs a lease-specific quote')
    if fields.get('insuranceRequired'):unknown.append('Required insurance premium is not priced')
    c=row.get('costInfo')
    if c:
        unknown=[]
        charges.extend([{'id':'usc_application','lowCents':6500,'highCents':6500,'basis':'person','period':'once','treatment':'upfront_fee','sourceUrl':c['fees']['sourceUrl']},
                        {'id':'usc_confirmation','lowCents':80000,'highCents':80000,'springSummerCents':40000,'basis':'person','period':'once','treatment':'credited_advance','sourceUrl':c['fees']['sourceUrl']}])
    return {'charges':charges,'unknownRecurringCosts':unknown,'uscMealPlan':c.get('mealPlan') if c else None,
            'includedUtilities':c['utilities']['included'] if c else fields.get('includedUtilities'),
            'feeFactsSource':fact.get('sourceUrl'),'sourceFactsCheckedOn':fact.get('checkedOn')}

def normalize(row,fact):
    from scraper.sharing import details
    sharing=row.get('sharingDetails') or details(row)
    beds=numeric_bedrooms(row);baths=row.get('baths');spec=row.get('unitSpecs','')
    if baths is None and row.get('source')=='usc_housing' and re.search(r'double bath|double-bath|\b\dB\dP-DB\b',spec,re.I):baths=2
    from scraper.quality import single_occupant
    cap,issues=limits(row,beds);maximum,extra=room_policy(row,fact)
    if single_occupant(row):cap=1  # a 'Private' studio/1-bed option is sold for one resident
    text=row.get('description','');adjustment=None
    surcharge=re.search(r'based on one person per sleeping room[^.]*\.\s*Additional occupants[^.]*\$(\d+) per additional person',text,re.I)
    if surcharge:
        adjustment={'kind':'extra_occupant_per_room','lowCents':int(surcharge[1])*100,'highCents':int(surcharge[1])*100,'includedPerRoom':1}
    elif extra and maximum:
        adjustment=dict(extra,kind='extra_occupant_per_room',includedPerRoom=1)
    elif re.search(r'additional (?:person|occupant|tenant)|extra (?:% )?rent',text,re.I) or (row.get('occupancy') or {}).get('perPersonTiers'):
        adjustment={'kind':'sharing_requires_quote','reason':'Occupancy-dependent pricing lacks an unambiguous current surcharge or baseline'}
    source=row.get('source');sid=row.get('sourceId','');parts=sid.split(':')
    measurements=[]
    for room in row.get('floorplanRooms') or []:
        if re.fullmatch(r'(?:(?:primary|master)\s+)?(?:bedroom|bed|br)\s*#?\s*\d*',room.get('label','').strip(),re.I) and room.get('sqft'):
            measurements.append({k:room.get(k) for k in ('label','w_ft','l_ft','sqft')})
    # Both adapters derive the middle component from a provider unit ID.
    unit_key=source+':'+':'.join(parts[:2]) if source in ('moo','tripalink') and len(parts)==3 else None
    scope='catalog_bed' if row.get('catalogRate') else 'bed' if row.get('priceBasis') in ('bed','person') else 'room' if row.get('isRoom') else 'unit'
    if rent_quote(row)['evidence']=='ambiguous_basis':issues.append(evidence(row,'price_basis_conflict','Legacy whole-unit basis is not established by a specific entire-unit quote'))
    return {'priceFacts':row.get('priceFacts'),'id':row['id'],'source':source,'sourceId':sid,'sourceUrl':row.get('url'),'checkedAt':row.get('checkedAt'),
        'propertyName':row.get('propertyName'),'buildingId':row.get('buildingId'),'address':row.get('address'),
        'headline':row.get('headline'),'unitSpecs':spec,'priceText':row.get('rentText'),'leaseTerm':row.get('leaseTerm'),
        'academicYear':(row.get('catalogRate') or {}).get('academicYear'),
        'bedrooms':beds,'bathrooms':baths,'bathroomEvidence':'source_specs_or_explicit_double_bath' if baths is not None else 'unknown',
        'scope':scope,'unitIdentity':unit_key,'unitIdentityEvidence':'provider_unit_id' if unit_key else 'not_linkable',
        'unitMaxPeople':cap,'roomMaxPeople':maximum,'additionalOccupantCharge':extra,'unitRentAdjustment':adjustment,
        'roomType':sharing.get('roomType') or row.get('roomType'),'sharingCount':sharing.get('peopleSharingOfferedBedroom'),'quote':rent_quote(row),'costs':cost_data(row,fact),
        'floorplanPricing':row.get('floorplanPricing') if source=='gateway' else None,
        'availableOn':row.get('available'),'status':row.get('status'),'recordType':row.get('recordType'),
        'staleSource':bool(row.get('stale')),
        'availabilityText':row.get('availableText'),'availabilityNote':row.get('availabilityNote'),
        'issues':issues,'evidence':[evidence(row,'source_record','Offer scope, provider identifiers, bedroom/bathroom fields and price basis')],
        'floorplanEvidence':{'measurements':measurements,'sourceUrls':row.get('floorplanImages') or [],
            'caveat':row.get('floorplanCaveat'),'kind':'OCR_screening_only','roomToAssignedUnitMatch':'unverified',
            'completeMeasurementCount':bool(beds is not None and len(measurements)==max(beds,1)),
            'sharingPermissionEstablished':False},
        'legacyCapacityIgnored':True}

def make_config(offer,rooms,pattern,support,mode,offers=None,notes=None):
    offers=offers or [offer];quote=offer['quote'];people=sum(pattern)
    rid='|'.join(o['id'] for o in offers)+'|'+','.join(map(str,pattern))+'|'+mode
    return {'id':stable_id(rid),'offerIds':[o['id'] for o in offers],'buildingId':offer['buildingId'],
        'propertyName':offer['propertyName'],'address':offer['address'],'bedrooms':offer['bedrooms'],'bathrooms':offer['bathrooms'],
        'unitIdentity':offer['unitIdentity'],'academicYear':offer['academicYear'],
        'scope':'unit' if len(rooms)>1 or offer['scope'] in ('unit','catalog_bed') else 'room',
        'pattern':list(pattern),'groupSize':people,'privateRoomCount':sum(n==1 for n in pattern),
        'sharedRoomCount':sum(n>1 for n in pattern),'unusedRoomCount':pattern.count(0),
        'support':support,'rooms':[dict(copy.deepcopy(room),occupants=n) for room,n in zip(rooms,pattern)],
        'pricing':{'mode':mode,'period':quote['period'],'evidence':quote['evidence'],
                   **({'billingKind':quote['billingKind']} if quote.get('billingKind') else {}),
                   'lowCents':quote['lowCents'] if mode=='unit_total' else None,'highCents':quote['highCents'] if mode=='unit_total' else None},
        'availability':{'kind':'catalog_assignment_required' if offer['recordType']=='university' else 'joint_room_booking_unconfirmed' if len(offers)>1 else 'source_offer_unconfirmed',
                        'allRoomsAvailableOn':max(o['availableOn'] for o in offers) if all(o['availableOn'] for o in offers) else None,
                        'sourceStatuses':sorted(set(str(o['status'] or 'unconfirmed') for o in offers)),
                        'sourceNotes':sorted(set(o['availabilityNote'] for o in offers if o['availabilityNote'])),
                        'staleSource':any(o['staleSource'] for o in offers)},
        'evidence':[e for o in offers for e in o['evidence']],
        'issues':[e for o in offers for e in o['issues']],
        'requirements':list(notes or [])}

def patterns(capacities,cap=None,symmetric=True):
    # Anonymous unit rooms are symmetric; named rooms/rates are not.
    symmetric=symmetric and len(set(capacities))==1
    for p in itertools.product(*(range(c+1) for c in capacities)):
        if not 1<=sum(p)<=MAX_PEOPLE or cap and sum(p)>cap:continue
        if symmetric and tuple(sorted(p))!=p:continue
        yield list(p)

def build_catalog(rows,generated,fee_facts=None,overrides=None):
    if fee_facts is None:
        path=ROOT/'data/fee_facts.json'
        fee_facts=json.loads(path.read_text())['facts'] if path.exists() else []
    if overrides is None:
        p=ROOT/'data/configuration_overrides.json'
        overrides=json.loads(p.read_text()).get('records',[]) if p.exists() else []
    overrides={o['listingId']:o for o in overrides}
    by_id={i:f for f in fee_facts for i in f.get('listingIds',[])}
    # A landlord's building catalog establishes rental use, not a unit that a
    # group can book. Keep it searchable on the map without inventing rooms.
    offers=[normalize(r,by_id.get(r['id'],{})) for r in rows if r.get('recordType')!='property'];by_offer={o['id']:o for o in offers}
    configs=[];gaps=[];raw={r['id']:r for r in rows}
    for o in offers:
        n=o['bedrooms'];row=raw[o['id']]
        if o['scope']=='unit' and n is not None:
            if o['quote']['evidence']=='ambiguous_basis':
                gaps.append({'offerId':o['id'],'reason':'ambiguous_price_basis_no_unit_configuration'});continue
            text=row.get('description','').split('Group housing page:')[0]
            override=overrides.get(o['id'])
            if override:
                if not override.get('sourceUrl') or not override.get('checkedOn') or not override.get('sourceDetail'):raise ValueError('Overrides require a source URL, checked date and source detail')
                caps=override.get('roomCapacities',[])
                if len(caps)!=max(n,1) or any(type(c) is not int or not 1<=c<=3 for c in caps):raise ValueError('Override roomCapacities must match bedroom count, each 1–3')
                if override.get('bathrooms') is not None:
                    b=override['bathrooms']
                    if type(b) not in (int,float) or not math.isfinite(b) or not 0<=b<=20:raise ValueError('Invalid override bathrooms')
                    o['bathrooms']=b
                for pattern in override.get('advertisedPatterns',[]):
                    if len(pattern)!=len(caps) or any(type(v) is not int or not 0<=v<=cap for v,cap in zip(pattern,caps)) or not sum(pattern):raise ValueError('Invalid override advertised pattern')
            per_room=1 if re.search(r'(?:one|1) student per bedroom',text,re.I) else 2
            nr=max(n,1);capacities=override['roomCapacities'] if override else [per_room]*nr
            # Sharing is always a candidate unless a specific room-level policy exists.
            for p in patterns(capacities,o['unitMaxPeople'],symmetric=not bool(override)):
                rooms=[{'id':'bedroom-'+str(i+1),'enclosed':n!=0,'maxPeople':c,
                         'capacityEvidence':'planning_limit_not_permission','bathroomAccess':'unknown'} for i,c in enumerate(capacities)]
                support='possible_requires_confirmation'
                if all(v<=1 for v in p) and o['unitMaxPeople'] is not None and not o['issues']:support='policy_supported'
                if override:
                    advertised=override.get('advertisedPatterns',[])
                    if p in advertised:support='explicit'
                    elif override.get('underoccupancyAllowed'):support='policy_supported'
                    for room in rooms:room['capacityEvidence']='reviewed_source_override'
                notes=['Full unit rent remains payable with fewer occupants','Confirm the exact bedroom arrangement and occupancy permission']
                if any(v==0 for v in p):notes.append('Unused bedrooms remain paid; no partial-unit discount assumed')
                mode='unit_total';adjust=o['unitRentAdjustment']
                if adjust and any(v>1 for v in p):
                    if adjust['kind']=='sharing_requires_quote' or any(v==0 for v in p):
                        mode='requires_quote';notes.append('Sharing surcharge or base occupancy needs a specific quote')
                    else:notes.append('Quoted additional-occupant charges are included in the room rent calculation')
                config=make_config(o,rooms,p,support,mode,notes=notes)
                if adjust and mode=='unit_total' and any(v>1 for v in p):
                    config['pricing']['perRoomAdditionsLowCents']=[max(0,v-adjust['includedPerRoom'])*adjust['lowCents'] for v in p]
                    config['pricing']['perRoomAdditionsHighCents']=[max(0,v-adjust['includedPerRoom'])*adjust['highCents'] for v in p]
                if override:config['evidence'].append({'kind':'reviewed_source_override','sourceUrl':override['sourceUrl'],'checkedAt':override['checkedOn'],'listingIds':[o['id']],'detail':override['sourceDetail']})
                configs.append(config)
        elif o['scope']=='room':
            base=o['sharingCount']
            if base is None:
                gaps.append({'offerId':o['id'],'reason':'bedroom_sharing_count_unconfirmed'});continue
            maximum=o['roomMaxPeople'] or base
            for n in range(base,maximum+1):
                room={'id':o['sourceId'].rsplit(':',1)[-1],'enclosed':True,'maxPeople':maximum,
                      'capacityEvidence':'published_room_policy' if o['roomMaxPeople'] else 'marketed_room_type',
                      'rate':o['quote'],'includedOccupants':base,'additionalOccupantCharge':o['additionalOccupantCharge'],'bathroomAccess':'unknown'}
                configs.append(make_config(o,[room],[n],'policy_supported' if n>base else 'explicit', 'room_quotes',notes=['Only the offered bedroom is covered; other bedrooms may have unrelated tenants']))
        elif (o['scope']=='bed' and o['roomType']=='shared' and n in (0,1) and not o['floorplanPricing']
              and o['quote']['lowCents'] is not None):
            # A studio/1-bed sold as shared beds: two people fill its one room, each paying the bed rate.
            room={'id':'bedroom-1','enclosed':n!=0,'maxPeople':2,'capacityEvidence':'marketed_room_type',
                  'rate':dict(o['quote'],basis='person'),'rateOfferId':o['id'],'bathroomAccess':'unknown'}
            configs.append(make_config(o,[room],[2],'explicit','provider_per_person',
                notes=['Each resident pays the shared bed rate','Confirm both beds can be leased together']))
    # Gateway advertises bedroom pricing by floor-plan category, not actual unit IDs.
    # Model group placements using that category's rates, explicitly requiring a
    # joint-booking quote. Never claim these rooms are a confirmed same-unit set.
    gateway=collections.defaultdict(list)
    for o in offers:
        fp=o.get('floorplanPricing')
        if fp:
            gateway[(o['buildingId'],fp['id'],fp['leaseLabel'],o['quote']['period'])].append(o)
    for _,group in sorted(gateway.items()):
        n=group[0]['bedrooms']
        if not n or n>MAX_ROOMS:continue
        rates={o['roomType']:o for o in group}
        for count in range(1,n+1):
            for pattern in itertools.combinations_with_replacement([1,2],count):
                kinds=['private' if people==1 else 'shared' for people in pattern]
                if any(kind not in rates for kind in kinds):continue
                chosen=[rates[kind] for kind in kinds]
                used=list({o['id']:o for o in chosen}.values())
                rooms=[{'id':'bedroom-'+str(i+1),'enclosed':True,'maxPeople':people,
                    'capacityEvidence':'marketed_room_type','rate':o['quote'],'rateOfferId':o['id'],
                    'bathroomAccess':'unknown'} for i,(people,o) in enumerate(zip(pattern,chosen))]
                notes=['Each resident pays the operator rate for their private or shared bedroom',
                       'Starting rates; confirm the final price and required fees',
                       'Equal monthly installments are not prorated; the lease term determines the number of payments']
                if count<n:notes.append('Only the offered bedroom is covered; other bedrooms may have unrelated tenants')
                if count>1:notes.append('Floor-plan pricing only; confirm the rooms can be booked together in one apartment')
                config=make_config(used[0],rooms,list(pattern),'explicit' if count==1 else 'possible_requires_confirmation',
                    'provider_per_person',offers=used,notes=notes)
                config['scope']='room' if count<n else 'floorplan'
                config['availability']['kind']='floorplan_group_booking_unconfirmed'
                config['evidence'].append(evidence(used[0],'floorplan_rate_schedule',
                    'Shared is two occupants each paying the shared rate; private is one occupant paying the private bedroom rate. No specific apartment assignment established.'))
                configs.append(config)
    # Complete same-unit room sets only. Missing or ambiguous rooms are never invented.
    grouped=collections.defaultdict(list)
    for o in offers:
        if o['unitIdentity'] and o['scope']=='room':grouped[o['unitIdentity']].append(o)
    for key,group in sorted(grouped.items()):
        if any(o['sharingCount'] is None for o in group):
            gaps.append({'unitIdentity':key,'reason':'bedroom_sharing_count_unconfirmed'});continue
        dims={(o['bedrooms'],o['bathrooms']) for o in group};names=[o['sourceId'].rsplit(':',1)[-1].lower().replace(' ','') for o in group]
        n=group[0]['bedrooms']
        if n==1:continue
        if n is None or len(dims)!=1 or len(group)!=n or len(set(names))!=n:
            gaps.append({'unitIdentity':key,'offerIds':[o['id'] for o in group],'reason':'incomplete_or_inconsistent_room_set'});continue
        group=sorted(group,key=lambda o:o['sourceId']);rooms=[]
        for o in group:
            base=o['sharingCount']
            rooms.append({'id':o['sourceId'].rsplit(':',1)[-1],'offerId':o['id'],'enclosed':True,'maxPeople':o['roomMaxPeople'] or base,
                          'capacityEvidence':'published_room_policy' if o['roomMaxPeople'] else 'marketed_private_room',
                          'rate':o['quote'],'includedOccupants':base,'additionalOccupantCharge':o['additionalOccupantCharge'],'bathroomAccess':'unknown'})
        for p in itertools.product(*(range(r['includedOccupants'],r['maxPeople']+1) for r in rooms)):
            if sum(p)>MAX_PEOPLE:continue
            caps=[o['unitMaxPeople'] for o in group if o['unitMaxPeople'] is not None]
            if caps and sum(p)>min(caps):continue
            configs.append(make_config(group[0],rooms,list(p),'policy_supported','room_quotes',offers=group,
                notes=['Provider unit ID matches; confirm simultaneous availability and joint booking','Each room has its own quoted rent; do not substitute a virtual whole-unit rate']))
    # USC apartment catalog: join exact configuration codes, never all beds in a building.
    usc=collections.defaultdict(list)
    for o in offers:
        if o['scope']!='catalog_bed':continue
        if re.search(r'one family room occupancy',raw[o['id']].get('description',''),re.I):
            gaps.append({'offerId':o['id'],'reason':'family_contract_not_individual_student_capacity'});continue
        code=o['sourceId'].split(':',1)[1]
        m=re.match(r'^(\d)B(\d+)P',code)
        if m:
            base=re.sub(r'-(?:SGLE|DBLE|SM|LG)$','',code)
            usc[(o['buildingId'],base,o['quote']['period'],o['academicYear'])].append(o)
        elif code in ('5PDBLE','5PTRPL') and o['bedrooms']==2:
            usc[(o['buildingId'],'5P-2BED',o['quote']['period'],o['academicYear'])].append(o)
    for (_,base,_,_),group in sorted(usc.items(),key=lambda kv:str(kv[0])):
        o=group[0];n=o['bedrooms']
        if not n or n>MAX_ROOMS:continue
        m=re.match(r'^(\d)B(\d+)P',base);total=int(m[2]) if m else 5
        if total<n or total>MAX_PEOPLE:continue  # family occupancy codes aren't student counts
        by_suffix={x['sourceId'].rsplit('-',1)[-1]:x for x in group}
        if base=='5P-2BED':capacities=[2,3];roles=['5PDBLE','5PTRPL']
        elif total==n:capacities=[1]*n;roles=['single']*n
        elif total==n*2:capacities=[2]*n;roles=['double']*n
        elif n<total<n*2:capacities=[1]*(2*n-total)+[2]*(total-n);roles=['SGLE' if c==1 else 'DBLE' for c in capacities]
        elif n==1:capacities=[total];roles=['single_room']
        else:
            gaps.append({'offerIds':[x['id'] for x in group],'reason':'catalog_total_does_not_define_bedroom_distribution'});continue
        rooms=[]
        for i,(capacity,role) in enumerate(zip(capacities,roles)):
            chosen=None
            if base=='5P-2BED':chosen=next((x for x in group if x['sourceId'].endswith(role)),None)
            elif role in ('SGLE','DBLE'):chosen=by_suffix.get(role)
            elif 'SM' in by_suffix or 'LG' in by_suffix:chosen=by_suffix.get('SM' if i==0 else 'LG')
            else:chosen=group[0]
            rooms.append({'id':'bedroom-'+str(i+1),'enclosed':True,'maxPeople':capacity,'capacityEvidence':'official_room_configuration_code',
                          'rate':chosen['quote'] if chosen else {'lowCents':None,'highCents':None,'period':o['quote']['period'],'basis':'person','evidence':'missing_room_category'},
                          'rateOfferId':chosen['id'] if chosen else None,'bathroomAccess':'unknown'})
        configs.append(make_config(o,rooms,capacities,'explicit_catalog','provider_per_person',offers=group,
                       notes=['Catalog configuration, not simultaneous vacancies or a guaranteed group assignment']))
        # A smaller group in a fixed-bed catalog requires a separate buyout/assignment quote.
        for p in patterns(capacities,symmetric=False):
            if p==capacities:continue
            configs.append(make_config(o,rooms,p,'possible_requires_confirmation','requires_quote',offers=group,
                notes=['Underoccupancy requires USC approval and an empty-bed/buyout quote','Do not multiply per-bed rates only by the reduced group size']))
    ids=[c['id'] for c in configs]
    if len(ids)!=len(set(ids)):raise ValueError('Configuration ID collision')
    return {'schemaVersion':SCHEMA_VERSION,'generated':generated,'moneyUnit':'USD cents','limits':{'maxRooms':MAX_ROOMS,'maxPeople':MAX_PEOPLE},
            'sourceFingerprint':hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest(),
            'offers':offers,'configurations':configs,'gaps':gaps,
            'summary':{'offers':len(offers),'configurations':len(configs),'support':dict(collections.Counter(c['support'] for c in configs)),
                       'gaps':dict(collections.Counter(g['reason'] for g in gaps))}}
