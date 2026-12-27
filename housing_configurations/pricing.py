"""Integer-cent cost sharing. Provider prices and roommate agreements stay distinct."""
from decimal import Decimal, ROUND_HALF_UP

def cents(value):
    return int((Decimal(str(value))*100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))

def apportion(total, weights):
    """Largest-remainder rounding; shares always add back to the original total."""
    if total < 0 or not weights or any(Decimal(str(w)) <= 0 for w in weights):
        raise ValueError('Positive weights and a nonnegative total are required')
    w=[Decimal(str(x)) for x in weights]; den=sum(w)
    exact=[Decimal(total)*x/den for x in w]; out=[int(x) for x in exact]
    order=sorted(range(len(w)), key=lambda i:(-(exact[i]-out[i]),i))
    for i in order[:total-sum(out)]: out[i]+=1
    return out

def capped_split(total, weights, caps):
    """Weighted water filling within each person's rent budget; never changes rent."""
    if sum(caps)<total: return None
    active=list(range(len(weights))); out=[0]*len(weights); remaining=total
    while active:
        shares=apportion(remaining,[weights[i] for i in active])
        clipped=[i for i,s in zip(active,shares) if s>caps[i]]
        if not clipped:
            for i,s in zip(active,shares):out[i]=s
            break
        for i in clipped:out[i]=caps[i];remaining-=caps[i];active.remove(i)
    return out

def split_unit(total, assignments, members, split):
    method=split.get('method','equal_rooms'); ids=[m['id'] for m in members]
    if method=='custom':
        amounts=split.get('amountsByMemberCents',{})
        if set(amounts)!=set(ids) or sum(amounts.values())!=total:
            raise ValueError('Custom rent shares must contain each member and sum to the full rent')
        return [amounts[i] for i in ids]
    if method=='equal_people': return apportion(total,[1]*len(ids))
    occupied=[i for i,a in enumerate(assignments) if a]
    rw=split.get('roomWeights') or [1]*len(assignments)
    if len(rw)!=len(assignments):raise ValueError('roomWeights must match the configuration room count')
    # Empty rooms still cost money: allocate the ENTIRE rent among occupied rooms.
    room_shares=apportion(total,[rw[i] for i in occupied]); amounts={i:0 for i in ids}
    for ri,rs in zip(occupied,room_shares):
        for i,s in zip(assignments[ri],apportion(rs,[1]*len(assignments[ri]))):amounts[i]=s
    if method=='equal_rooms':return [amounts[i] for i in ids]
    if method=='budget_fit':
        weights=[0]*len(ids)
        for ri in occupied:
            for i in assignments[ri]:weights[ids.index(i)]=Decimal(str(rw[ri]))/len(assignments[ri])
        caps=[m.get('rentBudgetCents',total) for m in members]
        return capped_split(total,weights,caps)
    raise ValueError('Unknown split method')

def quote(config, offers, assignments, members, split):
    """Return each person's rent interval in the source period, never annualized."""
    pricing=config['pricing']; ids=[m['id'] for m in members]
    if pricing['mode']=='requires_quote':return None
    if pricing['mode']=='unit_total':
        if pricing.get('lowCents') is None:return None
        def endpoint(which):
            base=pricing[which+'Cents'];byroom=pricing.get('perRoomAdditions'+which.title()+'Cents',[0]*len(assignments))
            total=base+sum(byroom)
            if split.get('method') in ('custom','equal_people'):return split_unit(total,assignments,members,split),total
            additions={i:0 for i in ids}
            for room,charge in zip(assignments,byroom):
                if room:
                    for i,share in zip(room,apportion(charge,[1]*len(room))):additions[i]+=share
            adjusted=[dict(m,rentBudgetCents=max(0,m.get('rentBudgetCents',total)-additions[m['id']])) for m in members]
            shares=split_unit(base,assignments,adjusted,split)
            return ([s+additions[i] for i,s in zip(ids,shares)] if shares is not None else None),total
        low,total_low=endpoint('low');high,total_high=endpoint('high')
        if low is None or high is None:return None
        return {'low':low,'high':high,'allocation':'roommate_agreement','period':pricing['period'],
                'priceEvidence':pricing['evidence'],'fullRentLowCents':total_low,'fullRentHighCents':total_high,
                'baseRentLowCents':pricing['lowCents'],'baseRentHighCents':pricing['highCents'],
                'sharingAdditionsLowCents':pricing.get('perRoomAdditionsLowCents',[]),'sharingAdditionsHighCents':pricing.get('perRoomAdditionsHighCents',[])}
    if split.get('method') not in (None,'provider','equal_rooms'):
        raise ValueError('Provider room/bed prices cannot be redistributed as if they were whole-unit rent')
    lo={i:0 for i in ids};hi={i:0 for i in ids}
    for room,people in zip(config['rooms'],assignments):
        rate=room.get('rate') or {}
        if not people:continue
        if rate.get('lowCents') is None:return None
        low,high=rate['lowCents'],rate['highCents']
        if rate['basis']=='person':
            for i in people:lo[i]+=low;hi[i]+=high
        else:
            extra=room.get('additionalOccupantCharge') or {}
            additional=max(0,len(people)-room.get('includedOccupants',1))
            if additional:
                if extra.get('lowCents') is None:return None
                low+=additional*extra['lowCents'];high+=additional*extra['highCents']
            for i,a,b in zip(people,apportion(low,[1]*len(people)),apportion(high,[1]*len(people))):lo[i]+=a;hi[i]+=b
    return {'low':[lo[i] for i in ids],'high':[hi[i] for i in ids],
            **({'billingKind':pricing['billingKind']} if pricing.get('billingKind') else {}),
            'allocation':'provider_rates_then_split_each_room' if pricing['mode']=='room_quotes' else 'provider_fixed_per_person',
            'period':pricing['period'],'priceEvidence':pricing['evidence'],
            'fullRentLowCents':sum(lo.values()),'fullRentHighCents':sum(hi.values())}
