"""Assign named people to bedrooms and check separate, period-specific budgets."""
import datetime, itertools, json, math
from .pricing import apportion, quote
from .utilities import estimated_status, utility_layer, validate_request as validate_utilities

SUPPORT={'explicit':0,'explicit_catalog':0,'policy_supported':1,'possible_requires_confirmation':2}

def integer(value,label,lo=0,hi=100000000):
    if isinstance(value,bool) or not isinstance(value,int) or not lo<=value<=hi:
        raise ValueError(label+' must be an integer in range '+str(lo)+'..'+str(hi))

def validate(query):
    if not isinstance(query,dict):raise ValueError('Request must be a JSON object')
    allowed={'members','period','bedrooms','bathrooms','includeUnknownBathrooms','includePossible',
             'includeUnknownPrices','includeEstimates','allowUnusedBedrooms','roomAssignments','split',
             'moveInBy','includeUnknownAvailability','limit','buildingId','additionalCostsByMemberCents',
             'assumeAdditionalCostsComplete','offerIds','academicYear','layout','collapse','groupRentBudgetCents','utilities'}
    if set(query)-allowed:raise ValueError('Unknown query fields: '+', '.join(sorted(set(query)-allowed)))
    members=query.get('members')
    if not isinstance(members,list) or not 1<=len(members)<=12:raise ValueError('Supply 1–12 members')
    ids=[]
    for m in members:
        if not isinstance(m,dict) or set(m)-{'id','privacy','rentBudgetCents','totalBudgetCents','studentLevel','maxRoommates'}:raise ValueError('Invalid member fields')
        if not isinstance(m.get('id'),str) or not 1<=len(m['id'])<=60:raise ValueError('Each member needs an ID of 1–60 characters')
        if m.get('privacy','either') not in ('private','shared','either'):raise ValueError('privacy must be private, shared, or either')
        if m.get('studentLevel') not in (None,'first_year','undergraduate','graduate'):raise ValueError('Unknown studentLevel')
        for k in ['rentBudgetCents','totalBudgetCents','maxRoommates']:
            if k in m:integer(m[k],k,hi=11 if k=='maxRoommates' else 100000000)
        ids.append(m['id'])
    if len(set(ids))!=len(ids):raise ValueError('Member IDs must be unique')
    if query.get('period') not in ('month','semester'):raise ValueError('period must be month or semester; no implicit conversions')
    if 'bedrooms' in query:integer(query['bedrooms'],'bedrooms',hi=8)
    if 'groupRentBudgetCents' in query:integer(query['groupRentBudgetCents'],'groupRentBudgetCents')
    if 'bathrooms' in query:
        b=query['bathrooms']
        if isinstance(b,bool) or not isinstance(b,(int,float)) or not math.isfinite(b) or not 0<=b<=20:raise ValueError('Invalid bathrooms')
    if 'collapse' in query and query['collapse']!='building':raise ValueError('collapse must be "building"')
    # One best result per property is small enough to return every matching property at once.
    if 'limit' in query:integer(query['limit'],'limit',1,400 if query.get('collapse') else 100)
    if 'layout' in query:
        shape=query['layout']
        if not isinstance(shape,list) or not 1<=len(shape)<=8:raise ValueError('layout must list 1–8 occupied room sizes')
        for size in shape:integer(size,'layout room size',1,12)
        if sum(shape)!=len(members):raise ValueError('layout room sizes must add up to the number of members')
    for key in ['buildingId','academicYear']:
        if key in query and not isinstance(query[key],str):raise ValueError(key+' must be a string')
    for key in ['includeUnknownBathrooms','includePossible','includeUnknownPrices','includeEstimates','allowUnusedBedrooms','includeUnknownAvailability','assumeAdditionalCostsComplete']:
        if key in query and not isinstance(query[key],bool):raise ValueError(key+' must be a boolean')
    if 'moveInBy' in query:
        try:datetime.date.fromisoformat(query['moveInBy'])
        except (TypeError,ValueError):raise ValueError('moveInBy must be YYYY-MM-DD')
    split=query.get('split',{})
    if not isinstance(split,dict) or set(split)-{'method','roomWeights','amountsByMemberCents','providerFallback'}:raise ValueError('Invalid split object')
    if 'providerFallback' in split and not isinstance(split['providerFallback'],bool):raise ValueError('providerFallback must be a boolean')
    method=split.get('method','equal_rooms')
    if method not in ('equal_rooms','equal_people','custom','budget_fit','provider'):raise ValueError('Invalid split method')
    if 'roomWeights' in split:
        w=split['roomWeights']
        if not isinstance(w,list) or not 1<=len(w)<=8 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or not 0<x<=100 for x in w):raise ValueError('roomWeights must be 1–8 positive numbers up to 100')
    for values,label in [(split.get('amountsByMemberCents'),'custom rent shares'),(query.get('additionalCostsByMemberCents'),'additional costs')]:
        if values is not None:
            if not isinstance(values,dict) or set(values)!=set(ids):raise ValueError(label+' must contain exactly all member IDs')
            for v in values.values():integer(v,label)
    if query.get('assumeAdditionalCostsComplete') and 'additionalCostsByMemberCents' not in query:
        raise ValueError('assumeAdditionalCostsComplete requires explicit additionalCostsByMemberCents for every member')
    if 'utilities' in query:
        validate_utilities(query['utilities'])
        # Per-member additions may already hold utility bills; layering estimates on top double counts.
        if 'additionalCostsByMemberCents' in query:raise ValueError('Use either utilities or additionalCostsByMemberCents, not both')
    if method=='custom' and 'amountsByMemberCents' not in split:raise ValueError('Custom split requires amountsByMemberCents')
    if 'roomAssignments' in query:
        a=query['roomAssignments']
        if not isinstance(a,list) or len(a)>8 or any(not isinstance(x,list) for x in a):raise ValueError('roomAssignments must be a list of member-ID lists')
        flat=[i for room in a for i in room]
        if any(not isinstance(i,str) for i in flat) or sorted(flat)!=sorted(ids):raise ValueError('roomAssignments must assign every member exactly once')
    if 'offerIds' in query and (not isinstance(query['offerIds'],list) or any(not isinstance(i,str) for i in query['offerIds'])):raise ValueError('offerIds must be a list of IDs')
    return query

def assignments(config,members,fixed=None,budget=None):
    byid={m['id']:m for m in members};pattern=config['pattern']
    def privacy_ok(ids):
        for i in ids:
            m=byid[i];p=m.get('privacy','either')
            if p=='private' and len(ids)!=1 or p=='shared' and len(ids)<2:return False
            if m.get('maxRoommates',11)<len(ids)-1:return False
        return True
    if fixed is not None:
        if len(fixed)==len(pattern) and [len(x) for x in fixed]==pattern and all(privacy_ok(a) for a in fixed):yield fixed
        return
    def visit(index,remaining,done):
        if budget is not None:
            budget['visits']+=1
            if budget['visits']>budget['maxVisits']:budget['truncated']=True;return
        if index==len(pattern):
            if not remaining:yield done
            return
        n=pattern[index]
        for chosen in itertools.combinations(remaining,n):
            if not privacy_ok(chosen):continue
            left=[i for i in remaining if i not in chosen]
            yield from visit(index+1,left,done+[list(chosen)])
            if budget is not None and budget['truncated']:return
    yield from visit(0,[m['id'] for m in members],[])

def recurring_costs(config,offers,assignment,members,request):
    """Known required recurring charges only. Upfront/deposit items stay separate."""
    ids=[m['id'] for m in members];lows=[0]*len(ids);highs=[0]*len(ids);unknown=[];items=[];upfront=[]
    # All joined room sets share the same property policy; don't multiply it per row.
    cost=offers[config['offerIds'][0]]['costs'];period=request['period']
    for charge in cost['charges']:
        if charge['period']=='once':upfront.append(charge);continue
        if charge['treatment']!='required_recurring':continue
        if charge['period']!=period:unknown.append('Required '+charge['id']+' has a different billing period');continue
        if charge['basis']!='person':unknown.append('Unknown assessment basis: '+charge['id']);continue
        for i in range(len(ids)):
            room_size=next(len(a) for a in assignment if ids[i] in a)
            amount=charge.get('doubleOccupancyCents') if room_size==2 else None
            low=amount if amount is not None else charge['lowCents'];high=amount if amount is not None else charge['highCents']
            lows[i]+=low;highs[i]+=high
        items.append(charge)
    unknown.extend(cost['unknownRecurringCosts'])
    meal=cost.get('uscMealPlan')
    if meal:
        for i,m in enumerate(members):
            level=m.get('studentLevel');amount=None
            if level=='graduate':amount=0
            elif level=='first_year':amount=meal['cardinalPerSemester']*100
            elif level=='undergraduate':amount=(meal['cardinalPerSemester'] if meal['category']=='full' else meal['flex120PerSemester'])*100
            else:unknown.append('Student standing needed to determine meal plan for '+m['id'])
            if amount is not None:
                if period=='semester':lows[i]+=amount;highs[i]+=amount
                elif amount:unknown.append('Semester meal plan cannot be silently converted to month for '+m['id'])
                items.append({'id':'usc_meal_plan','memberId':m['id'],'amountCents':amount,'period':'semester','sourceUrl':meal['sourceUrl']})
    additions=request.get('additionalCostsByMemberCents',{})
    for i,person in enumerate(ids):lows[i]+=additions.get(person,0);highs[i]+=additions.get(person,0)
    assumption=request.get('assumeAdditionalCostsComplete',False)
    # User estimates may cover private utility/insurance uncertainty, but cannot erase
    # missing standing or cross-period USC obligations.
    unresolved=[u for u in unknown if ('Student standing' in u or 'cannot be silently' in u)] if assumption else unknown
    return {'low':lows,'high':highs,'unresolved':list(dict.fromkeys(unresolved)),
            'sourceUnknowns':list(dict.fromkeys(unknown)),'items':items,'upfront':upfront,
            'completeness':'user_estimate' if assumption and not unresolved else 'incomplete' if unresolved else 'known_required_recurring',
            'additionalCostsByMemberCents':additions}

def shape_of(pattern):
    """Occupied room sizes, order-free: [2,0,1] and [1,2] are the same arrangement."""
    return tuple(sorted(p for p in pattern if p))

def result_order(r):
    return (SUPPORT[r['support']],r['budgetStatus']=='indeterminate',r['costs']['completeness']=='incomplete',
            sum(m['rentHighCents'] or 0 for m in r['members']) if r['rent'] else float('inf'),r['configurationId'])

def collapse_by_building(results):
    """Best option per property. A priced, determinate option beats an unpriced one."""
    groups={}
    for index,r in enumerate(results):groups.setdefault(r['buildingId'],[]).append((index,r))
    kept=[]
    for rows in groups.values():
        _,best=min(rows,key=lambda row:(row[1]['budgetStatus']=='indeterminate',row[0]))
        kept.append(dict(best,buildingMatches=len(rows),
                         buildingLayouts=[list(s) for s in sorted({shape_of(r['pattern']) for _,r in rows})]))
    kept.sort(key=result_order)
    return kept

def search_catalog(catalog,query):
    query=validate(query);members=query['members'];offers={o['id']:o for o in catalog['offers']};results=[]
    budget={'visits':0,'maxVisits':50000,'truncated':False};counts={}
    want_shape=tuple(sorted(query['layout'])) if query.get('layout') else None
    split=query.get('split',{});facets={}
    # An omitted offerIds is unrestricted; an explicit empty list means the listing filter matched nothing.
    offer_filter=frozenset(query['offerIds']) if 'offerIds' in query else None
    group_cap=query.get('groupRentBudgetCents')
    def reject(reason):counts[reason]=counts.get(reason,0)+1
    for c in catalog['configurations']:
        if c['groupSize']!=len(members) or c['pricing']['period']!=query['period']:continue
        if 'bedrooms' in query and c['bedrooms']!=query['bedrooms']:continue
        if 'bathrooms' in query and c['bathrooms']!=query['bathrooms']:
            if c['bathrooms'] is not None or not query.get('includeUnknownBathrooms',False):continue
        if query.get('buildingId') and c['buildingId']!=query['buildingId']:continue
        if query.get('academicYear') and c['academicYear']!=query['academicYear']:continue
        if offer_filter is not None and offer_filter.isdisjoint(c['offerIds']):continue
        if not query.get('allowUnusedBedrooms',False) and c['unusedRoomCount']:continue
        if c['support']=='possible_requires_confirmation' and not query.get('includePossible',False):continue
        if c['issues'] and not query.get('includePossible',False):continue
        if c['pricing']['evidence']=='model_estimate' and not query.get('includeEstimates',False):continue
        if query.get('moveInBy'):
            date=c['availability']['allRoomsAvailableOn']
            if date is None and not query.get('includeUnknownAvailability',False):continue
            if date is not None and date>query['moveInBy']:continue
        statuses=c['availability']['sourceStatuses']
        if any(s in ('unavailable','rented','rented_out') for s in statuses):continue
        eligible=False
        # A group-wide preference (even split, fit budgets) only applies where the group shares
        # one rent. With providerFallback, operator-priced rooms keep their own prices instead
        # of dropping out of the search.
        config_split=split
        if split.get('providerFallback') and c['pricing']['mode']!='unit_total' and split.get('method') in ('equal_people','budget_fit'):
            config_split={'method':'provider'}
        for a in assignments(c,members,query.get('roomAssignments'),budget):
            if split.get('roomWeights') and len(split['roomWeights'])!=len(a):continue
            try:rent=quote(c,offers,a,members,config_split)
            except ValueError as error:
                # Custom amounts can be valid for one apartment total and not another.
                reject(str(error));continue
            # A known whole-unit rent that the group's caps cannot cover is over budget, not unpriced.
            if rent is None and config_split.get('method')=='budget_fit' and c['pricing']['mode']=='unit_total' and c['pricing'].get('lowCents') is not None:
                reject('budgets_cannot_cover_rent');continue
            if rent is None and not query.get('includeUnknownPrices',False):reject('unpriced_or_unaffordable_allocation');continue
            costs=recurring_costs(c,offers,a,members,query);people=[];uncertain=False;over=False
            if 'utilities' in query:costs['utilities']=utility_layer(c,offers,a,members,query)
            for i,m in enumerate(members):
                rl=rent['low'][i] if rent else None;rh=rent['high'][i] if rent else None
                tl=rl+costs['low'][i] if rl is not None else None;th=rh+costs['high'][i] if rh is not None else None
                reasons=[];state='within_known_budget'
                if not rent:state='unknown';uncertain=True
                if 'rentBudgetCents' in m:
                    if rl is None:uncertain=True;state='unknown'
                    elif rl>m['rentBudgetCents']:over=True;state='over_budget'
                    elif rh>m['rentBudgetCents']:uncertain=True;state='uncertain'
                if 'totalBudgetCents' in m:
                    if tl is None:uncertain=True;state='unknown'
                    elif tl>m['totalBudgetCents']:over=True;state='over_budget'
                    elif th>m['totalBudgetCents'] or costs['unresolved']:uncertain=True;state='uncertain'
                if costs['unresolved']:reasons.append('Recurring total is a known minimum, not a complete bill')
                person={'memberId':m['id'],'roomIndex':next(j for j,room in enumerate(a) if m['id'] in room),
                    'rentLowCents':rl,'rentHighCents':rh,'knownTotalLowCents':tl,'knownTotalHighCents':th,
                    'budgetStatus':state,'notes':reasons}
                u=costs.get('utilities')
                if u:
                    # A separate estimate layer: never folded into the known total or the fit/over decision.
                    ul,uh=u['lowCents'][i],u['highCents'][i]
                    person.update(utilitiesLowCents=ul,utilitiesHighCents=uh,
                        estimatedTotalLowCents=tl+ul if tl is not None else None,estimatedTotalHighCents=th+uh if th is not None else None,
                        estimatedBudgetStatus=estimated_status(m,tl,th,ul,uh,u,costs['unresolved']))
                people.append(person)
            if over:reject('individual_budget_exceeded');continue
            # A whole-group cap is checked on the combined rent, independently of each member's own cap.
            if group_cap is not None:
                if not rent:uncertain=True
                elif sum(rent['low'])>group_cap:reject('group_budget_exceeded');continue
                elif sum(rent['high'])>group_cap:uncertain=True
            if uncertain and not query.get('includeUnknownPrices',False):reject('budget_or_price_indeterminate');continue
            # Layout facet counts every feasible arrangement, so a UI can offer real alternatives
            # even while one layout is selected.
            shape=shape_of(c['pattern']);facet=facets.setdefault(shape,{'configurations':0,'buildings':set()})
            facet['configurations']+=1;facet['buildings'].add(c['buildingId'])
            if want_shape and shape!=want_shape:reject('different_layout');break
            results.append({'configurationId':c['id'],'offerIds':c['offerIds'],'buildingId':c['buildingId'],
                'propertyName':c['propertyName'],'address':c['address'],'scope':c['scope'],'bedrooms':c['bedrooms'],'bathrooms':c['bathrooms'],
                'unitIdentity':c['unitIdentity'],'academicYear':c['academicYear'],
                'groupSize':c['groupSize'],'privateRoomCount':c['privateRoomCount'],'sharedRoomCount':c['sharedRoomCount'],
                'unusedRoomCount':c['unusedRoomCount'],'rooms':c['rooms'],
                'sourceOffers':[{k:offers[oid].get(k) for k in ('id','sourceId','sourceUrl','checkedAt','headline','unitSpecs','priceText','availableOn','priceFacts')} for oid in c['offerIds']],
                'support':c['support'],'pattern':c['pattern'],'roomAssignments':a,'period':query['period'],
                'members':people,'rent':rent,'costs':costs,'availability':c['availability'],
                'requirements':c['requirements'],'evidence':c['evidence'],'issues':c['issues'],
                'budgetStatus':'indeterminate' if uncertain else 'fits_known_budgets',
                'splitApplied':config_split.get('method','equal_rooms'),'pricingMode':c['pricing']['mode'],
                'occupancyPermission':'requires_confirmation' if c['support']=='possible_requires_confirmation' else 'published_configuration_or_policy',
                'eligibility':'Not evaluated; confirm student/class/other housing restrictions'})
            eligible=True;break  # one feasible assignment per configuration; no duplicate permutations
        if budget['truncated']:break
    results.sort(key=result_order)
    limit=query.get('limit',50);buildings=len({r['buildingId'] for r in results})
    shown=collapse_by_building(results) if query.get('collapse')=='building' else results
    layouts=sorted(({'pattern':list(s),'configurations':f['configurations'],'buildings':len(f['buildings'])} for s,f in facets.items()),
                   key=lambda x:(-x['buildings'],x['pattern']))
    return {'schemaVersion':1,'catalogGenerated':catalog['generated'],'sourceFingerprint':catalog['sourceFingerprint'],
            'period':query['period'],'moneyUnit':'USD cents','matchedConfigurations':len(results),'matchedBuildings':buildings,
            'collapsed':query.get('collapse'),'layouts':layouts,
            'returned':len(shown[:limit]),'results':shown[:limit],'rejections':counts,
            'searchIncomplete':budget['truncated'],'assignmentVisits':budget['visits'],
            'notes':['Configuration compatibility is not a vacancy guarantee','Monthly and semester prices are never compared or converted','Rent allocation does not change the provider contract']}
