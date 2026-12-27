"""Service-by-service utility bill layer, kept apart from rent and known required charges.

Each service ends in exactly one state, so nothing is counted twice or silently zero:
  included       named as included in the rent/contract (adds nothing)
  package        covered by a documented recurring utility charge already in the known total (adds nothing)
  user           the caller's own monthly amount for the whole unit
  allowance      a public Los Angeles allowance range by bedroom count (a stand-in for usage, not a bill)
  not_estimated  no defensible number; named so an "all-in" figure never hides it
"""
import json
from pathlib import Path
from .pricing import apportion

SERVICES=('electric','gas','water','trash','internet')
# Listing/contract wording -> service. "hot water" and TV are not whole services; sewer rides with water.
ALIAS={'electricity':'electric','electric':'electric','gas':'gas','water':'water','sewer':'water',
       'trash':'trash','internet':'internet','wifi':'internet','high-speed wifi':'internet'}
ALLOWANCES=json.loads((Path(__file__).with_name('utility_allowances.json')).read_text())
MAX_USER_CENTS=500000

def validate_request(value):
    if not isinstance(value,dict) or set(value)-{'estimate','unitMonthlyCents'}:raise ValueError('Invalid utilities object')
    if 'estimate' in value and not isinstance(value['estimate'],bool):raise ValueError('utilities.estimate must be a boolean')
    amounts=value.get('unitMonthlyCents',{})
    if not isinstance(amounts,dict) or set(amounts)-set(SERVICES):raise ValueError('utilities.unitMonthlyCents keys must be among '+', '.join(SERVICES))
    for v in amounts.values():
        if isinstance(v,bool) or not isinstance(v,int) or not 0<=v<=MAX_USER_CENTS:
            raise ValueError('utilities.unitMonthlyCents values must be integers in range 0..'+str(MAX_USER_CENTS))

def included_services(cost):
    return {ALIAS[s.strip().lower()] for s in (cost.get('includedUtilities') or []) if s.strip().lower() in ALIAS}

def member_weights(config,assignment,ids):
    """Each member's fraction of the whole-unit bill. A whole unit is shared by the group, empty
    rooms included; rooms in a larger shared unit carry one bedroom's share each."""
    if config['scope']=='unit':return {i:(1,len(ids)) for i in ids}
    beds=config.get('bedrooms')
    if not beds:return None
    out={}
    for room in assignment:
        for i in room:out[i]=(1,beds*len(room))
    return out

def split(total,weights,ids):
    """Integer cents per member; shares of one room's or unit's bill add back exactly."""
    groups={}
    for i in ids:groups.setdefault(weights[i],[]).append(i)
    out={}
    for (num,den),people in groups.items():
        # Everyone in a group has the same fraction; apportion that group's combined slice.
        whole=total*num*len(people)//den if den else 0
        for i,s in zip(people,apportion(whole,[1]*len(people)) if whole else [0]*len(people)):out[i]=s
    return [out[i] for i in ids]

def utility_layer(config,offers,assignment,members,request):
    ids=[m['id'] for m in members];period=request['period'];opts=request.get('utilities') or {}
    cost=offers[config['offerIds'][0]]['costs']
    included=included_services(cost)
    package=next((c for c in cost['charges'] if c['id']=='utilities' and c['treatment']=='required_recurring'),None)
    user=opts.get('unitMonthlyCents',{});estimate=opts.get('estimate',True)
    beds=config.get('bedrooms');column=min(4,beds) if isinstance(beds,int) and beds>=0 else None
    weights=member_weights(config,assignment,ids)
    lows=[0]*len(ids);highs=[0]*len(ids);rows=[];missing=[]
    for s in SERVICES:
        row={'service':s}
        if s in included:row.update(status='included')
        elif package and s!='internet':
            # A flat package that names no services is assumed to cover the metered basics, as
            # advertised; its own cost is already in the known recurring total.
            row.update(status='package',coverageConfirmed=False,sourceUrl=package.get('sourceUrl'))
        elif period!='month':row.update(status='not_estimated',reason='monthly_bills_not_converted_to_semester')
        elif weights is None:row.update(status='not_estimated',reason='unit_bedrooms_unknown')
        elif s in user:row.update(status='user',unitLowCents=user[s],unitHighCents=user[s])
        elif estimate and s in ALLOWANCES['services'] and column is not None:
            a=ALLOWANCES['services'][s]
            row.update(status='allowance',unitLowCents=a['low'][column]*100,unitHighCents=a['high'][column]*100,
                       bedroomColumn=column,**({'capped':True} if beds>4 else {}))
        else:row.update(status='not_estimated',reason='no_public_allowance' if s not in ALLOWANCES['services'] else 'unit_bedrooms_unknown' if column is None else 'estimate_off')
        if 'unitLowCents' in row:
            lo=split(row['unitLowCents'],weights,ids);hi=split(row['unitHighCents'],weights,ids)
            row['lowCents']=lo;row['highCents']=hi
            lows=[a+b for a,b in zip(lows,lo)];highs=[a+b for a,b in zip(highs,hi)]
        if row['status']=='not_estimated':missing.append(s)
        rows.append(row)
    kinds={r['status'] for r in rows}
    return {'period':period,'services':rows,'lowCents':lows,'highCents':highs,'missing':missing,
            'coverage':'complete' if not missing else 'partial',
            'containsEstimate':'allowance' in kinds,'containsUserAmounts':'user' in kinds,
            'split':'whole_unit_equal' if config['scope']=='unit' else 'per_bedroom_then_room_occupants',
            'allowanceSource':{k:ALLOWANCES[k] for k in ('source','sourceUrl','effective')} if 'allowance' in kinds else None}

# The catalog's blanket caveat on every off-campus offer; the layer itself answers its utility half.
GENERIC_CAVEAT='Unverified required charges or utility usage may remain'

def estimated_status(member,known_low,known_high,util_low,util_high,layer,unresolved):
    """Budget check against the estimate. Informational only: estimates never remove a result."""
    cap=member.get('totalBudgetCents')
    if cap is None or known_low is None:return None
    if known_low+util_low>cap:return 'over_budget'
    specific=[u for u in unresolved if u!=GENERIC_CAVEAT]
    if known_high+util_high>cap or layer['missing'] or specific:return 'uncertain'
    return 'within_estimate'
