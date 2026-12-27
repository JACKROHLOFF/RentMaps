import copy, json, unittest
from .catalog import build_catalog
from .pricing import apportion, capped_split
from .search import search_catalog, validate

def unit(id='unit',**kw):
    r=dict(id=id,source='appfolio',sourceId=id,operator='Test Operator',url='https://example.com/'+id,
           buildingId='building',propertyName='Example',address='Example address',checkedAt='2026-11-04',
           beds=2,baths=2,rent=4200,priceBasis='unit',isRoom=False,roomType=None,description='MAX OCCUPANCY: 5',
           unitSpecs='2 bd / 2 ba',available='2027-08-01',recordType='listing',status=None)
    r.update(kw);return r

def request(**kw):
    q={'members':[{'id':'solo','privacy':'private'},{'id':'a','privacy':'shared'},{'id':'b','privacy':'shared'}],
       'period':'month','bedrooms':2,'bathrooms':2,'includePossible':True}
    q.update(kw);return q

def catalog(rows,**kw):return build_catalog(rows,'2026-11-04',fee_facts=[],**kw)

class ConfigurationTests(unittest.TestCase):
    def test_mixed_two_bed_two_bath(self):
        c=catalog([unit()]);out=search_catalog(c,request())
        self.assertTrue(out['results']);x=out['results'][0]
        self.assertEqual(x['pattern'],[1,2]);self.assertEqual([p['rentLowCents'] for p in x['members']],[210000,105000,105000])
        self.assertEqual(x['support'],'possible_requires_confirmation')
        self.assertFalse(search_catalog(c,request(includePossible=False))['results'])

    def test_shared_studio_pair_pays_bed_rate_each_and_private_studio_is_solo(self):
        shared=unit('s',source='entrata',sourceId='x:301:Shared',beds=0,baths=1,rent=1380,priceBasis='bed',isRoom=True,
                    roomType='shared',description='',unitSpecs='Studio',rentText='Shared: base $1,380.00/mo')
        private=unit('p',source='entrata',sourceId='x:301:Private',beds=0,baths=1,rent=2350,description='',unitSpecs='Studio',
                     rentText='Private: base $2,350.00/mo')
        c=catalog([shared,private])
        pair=[x for x in c['configurations'] if x['offerIds']==['s']]
        self.assertEqual([x['pattern'] for x in pair],[[2]])
        self.assertEqual([x['pattern'] for x in c['configurations'] if x['offerIds']==['p']],[[1]])
        out=search_catalog(c,{'members':[{'id':'a'},{'id':'b'}],'period':'month','includePossible':True})
        self.assertEqual([p['rentLowCents'] for p in out['results'][0]['members']],[138000,138000])

    def test_five_person_limit_does_not_invent_triple(self):
        c=catalog([unit()]);self.assertFalse(any(x['groupSize']==5 for x in c['configurations']))
        self.assertEqual(max(max(x['pattern']) for x in c['configurations']),2)

    def test_underfill_keeps_full_unit_rent(self):
        out=search_catalog(catalog([unit()]),request(members=[{'id':'a'},{'id':'b'}]))
        self.assertEqual(out['results'][0]['rent']['fullRentLowCents'],420000)
        self.assertEqual([p['rentLowCents'] for p in out['results'][0]['members']],[210000,210000])

    def test_reviewed_explicit_configuration_and_underoccupancy(self):
        over=[{'listingId':'unit','sourceUrl':'https://example.com/policy','checkedOn':'2026-11-04',
               'sourceDetail':'Test fixture: approved double and triple rooms with flexible group size',
               'roomCapacities':[2,3],'advertisedPatterns':[[2,3]],'underoccupancyAllowed':True}]
        c=catalog([unit()],overrides=over)
        full=next(x for x in c['configurations'] if x['pattern']==[2,3]);self.assertEqual(full['support'],'explicit')
        part=search_catalog(c,request(includePossible=False))['results'][0]
        self.assertEqual(part['rent']['fullRentLowCents'],420000)
        self.assertEqual(part['support'],'policy_supported')

    def test_individual_budgets_not_average(self):
        q=request(members=[{'id':'solo','privacy':'private','rentBudgetCents':150000},
                           {'id':'a','privacy':'shared','rentBudgetCents':150000},
                           {'id':'b','privacy':'shared','rentBudgetCents':150000}])
        self.assertFalse(search_catalog(catalog([unit()]),q)['results'])
        q['split']={'method':'equal_people'}
        self.assertEqual([x['rentLowCents'] for x in search_catalog(catalog([unit()]),q)['results'][0]['members']],[140000]*3)

    def test_weights_custom_and_budget_fit(self):
        c=catalog([unit()]);q=request(split={'method':'equal_rooms','roomWeights':[1.2,1]})
        out=search_catalog(c,q)['results'][0];self.assertEqual(sum(x['rentLowCents'] for x in out['members']),420000)
        q=request(split={'method':'custom','amountsByMemberCents':{'solo':180000,'a':120000,'b':120000}})
        self.assertEqual(search_catalog(c,q)['results'][0]['members'][0]['rentLowCents'],180000)
        q['split']['amountsByMemberCents']['solo']=170000
        self.assertFalse(search_catalog(c,q)['results'])
        q=request(split={'method':'budget_fit'},members=[{'id':'solo','privacy':'private','rentBudgetCents':180000},
                 {'id':'a','privacy':'shared','rentBudgetCents':120000},{'id':'b','privacy':'shared','rentBudgetCents':120000}])
        out=search_catalog(c,q)['results'][0];self.assertEqual([x['rentLowCents'] for x in out['members']],[180000,120000,120000])
        self.assertEqual(out['pricingMode'],'unit_total')
        # Caps that cannot cover a known rent are over budget, never "price unknown".
        for m in q['members']:m['rentBudgetCents']=100000
        out=search_catalog(c,dict(q,includeUnknownPrices=True))
        self.assertFalse(out['results']);self.assertIn('budgets_cannot_cover_rent',out['rejections'])

    def test_rounding_and_infeasible_caps(self):
        self.assertEqual(apportion(100,[1,1,1]),[34,33,33]);self.assertIsNone(capped_split(100,[1,1],[40,40]))

    def test_empty_bedroom_not_free(self):
        q=request(members=[{'id':'solo','privacy':'private'}],allowUnusedBedrooms=True)
        out=search_catalog(catalog([unit()]),q)['results'][0]
        self.assertEqual(out['members'][0]['rentLowCents'],420000)
        self.assertFalse(search_catalog(catalog([unit()]),dict(q,allowUnusedBedrooms=False))['results'])

    def test_bathrooms_unknown_do_not_match_two(self):
        c=catalog([unit(baths=None)]);self.assertFalse(search_catalog(c,request())['results'])
        self.assertTrue(search_catalog(c,request(includeUnknownBathrooms=True))['results'])

    def test_legacy_capacity_and_floor_area_are_not_permission(self):
        r=unit(description='',occupancy={'real':{'max':19},'confidence':'stated'},floorplanRooms=[{'label':'BEDROOM','sqft':180}])
        c=catalog([r]);self.assertIsNone(c['offers'][0]['unitMaxPeople'])
        self.assertTrue(all(x['support']=='possible_requires_confirmation' for x in c['configurations']))

    def test_no_room_join_across_building(self):
        a=unit('a',source='tripalink',sourceId='p:u1:r1',isRoom=True,priceBasis='room',roomType='private')
        b=unit('b',source='tripalink',sourceId='p:u2:r2',isRoom=True,priceBasis='room',roomType='private')
        c=catalog([a,b]);self.assertFalse(any(len(x['offerIds'])>1 for x in c['configurations']))
        self.assertEqual(len(c['gaps']),2)

    def test_complete_unit_rooms_prices_and_dates(self):
        desc='Occupancy: 2 tenant max per room; $100 per month additional tenant fee'
        a=unit('a',source='tripalink',sourceId='p:u:r1',isRoom=True,priceBasis='room',roomType='private',rent=1400,description=desc)
        b=unit('b',source='tripalink',sourceId='p:u:r2',isRoom=True,priceBasis='room',roomType='private',rent=1000,description=desc,available='2028-08-01')
        c=catalog([a,b]);out=search_catalog(c,request())['results'][0]
        self.assertEqual([p['rentLowCents'] for p in out['members']],[140000,55000,55000])
        self.assertEqual(out['rent']['fullRentLowCents'],250000)
        self.assertFalse(search_catalog(c,request(moveInBy='2027-09-01'))['results'])

    def test_per_bed_offer_cannot_be_split_or_synthesized(self):
        r=unit(isRoom=True,priceBasis='bed',roomType='shared',rent=900)
        c=catalog([r]);self.assertEqual(c['offers'][0]['scope'],'bed');self.assertFalse(c['configurations'])

    def test_full_shared_room_rent_already_covers_double(self):
        r=unit(isRoom=True,priceBasis='room',roomType='shared',rent=1600,description='Double occupancy bedroom; price covers the entire bedroom')
        q=request(members=[{'id':'a','privacy':'shared'},{'id':'b','privacy':'shared'}])
        out=search_catalog(catalog([r]),q)['results'][0]
        self.assertEqual([p['rentLowCents'] for p in out['members']],[80000,80000])

    def test_shared_room_without_count_does_not_invent_double(self):
        r=unit(isRoom=True,priceBasis='room',roomType='shared',rent=1600)
        c=catalog([r])
        self.assertFalse(c['configurations'])
        self.assertEqual(c['gaps'][0]['reason'],'bedroom_sharing_count_unconfirmed')

    def usc_pair(self):
        out=[]
        for suffix,amount,roomtype in [('SGLE',8500,'private'),('DBLE',6900,'shared')]:
            r=unit(suffix,source='usc_housing',sourceId='village:2B3P-'+suffix,isRoom=True,priceBasis='person',roomType=roomtype,
                rent=None,recordType='university',status='catalog',description='',beds=2,baths=None,
                catalogRate={'amount':amount,'period':'semester','academicYear':'2026-2027'})
            r['costInfo']={'utilities':{'included':['electricity','water']},'fees':{'sourceUrl':'https://example.com/fees'},
                          'mealPlan':{'category':'undergraduate-apartment','cardinalPerSemester':4219,'flex120PerSemester':2074,'sourceUrl':'https://example.com/meals'}}
            out.append(r)
        return out

    def test_usc_single_double_quotes_are_not_equalized(self):
        c=catalog(self.usc_pair());q=request(period='semester',bathrooms=2,includeUnknownBathrooms=True,includePossible=False)
        out=search_catalog(c,q)['results'][0]
        self.assertEqual(out['pattern'],[1,2]);self.assertEqual([m['rentLowCents'] for m in out['members']],[850000,690000,690000])
        self.assertEqual(out['support'],'explicit_catalog')
        q['split']={'method':'equal_people'};self.assertFalse(search_catalog(c,q)['results'])

    def test_usc_underoccupancy_needs_quote(self):
        c=catalog(self.usc_pair());q=request(members=[{'id':'a'},{'id':'b'}],period='semester',includeUnknownBathrooms=True)
        self.assertFalse(search_catalog(c,q)['results'])
        q['includeUnknownPrices']=True;out=search_catalog(c,q)['results'][0]
        self.assertIsNone(out['rent']);self.assertEqual(out['budgetStatus'],'indeterminate')

    def test_meal_plan_per_person_and_unknown_standing(self):
        c=catalog(self.usc_pair());q=request(period='semester',includeUnknownBathrooms=True,includePossible=False)
        for m in q['members']:m.update(studentLevel='undergraduate',totalBudgetCents=1100000)
        out=search_catalog(c,q)['results'][0]
        self.assertEqual(out['members'][0]['knownTotalLowCents'],1057400)
        del q['members'][0]['studentLevel'];self.assertFalse(search_catalog(c,q)['results'])
        q['assumeAdditionalCostsComplete']=True;q['additionalCostsByMemberCents']={m['id']:0 for m in q['members']}
        self.assertFalse(search_catalog(c,q)['results'])

    def test_unknown_utilities_do_not_pass_total_budget(self):
        q=request()
        for m in q['members']:m['totalBudgetCents']=300000
        self.assertFalse(search_catalog(catalog([unit()]),q)['results'])
        q['additionalCostsByMemberCents']={m['id']:10000 for m in q['members']};q['assumeAdditionalCostsComplete']=True
        out=search_catalog(catalog([unit()]),q)['results'][0]
        self.assertEqual(out['costs']['completeness'],'user_estimate')
        self.assertEqual(out['members'][0]['knownTotalLowCents'],220000)

    def test_estimates_opt_in_and_period_isolation(self):
        r=unit(rent=None,estimate={'low':4000,'mid':4200,'high':4500})
        c=catalog([r]);self.assertFalse(search_catalog(c,request())['results'])
        self.assertTrue(search_catalog(c,request(includeEstimates=True))['results'])
        self.assertFalse(search_catalog(c,request(period='semester',includeEstimates=True))['results'])

    def test_fixed_assignment_and_max_roommates(self):
        c=catalog([unit()]);q=request(roomAssignments=[['solo'],['a','b']]);self.assertTrue(search_catalog(c,q)['results'])
        q['members'][1]['maxRoommates']=0;self.assertFalse(search_catalog(c,q)['results'])

    def test_input_validation(self):
        cases=[request(members=[{'id':'x'},{'id':'x'}]),request(period='year'),request(bedrooms=True),
               request(split={'method':'custom','amountsByMemberCents':{'solo':-1,'a':1,'b':1}}),
               request(split={'roomWeights':[float('nan')]}),request(moveInBy='not a date'),
               request(roomAssignments=[['solo','a']]),request(includePossible='yes')]
        for q in cases:
            with self.subTest(q=q),self.assertRaises(ValueError):validate(q)

    def test_build_does_not_mutate_legacy_records(self):
        rows=[unit()]+self.usc_pair();before=copy.deepcopy(rows);catalog(rows)
        self.assertEqual(rows,before)

    def test_usc_double_triple_and_underfill(self):
        rows=[]
        for suffix,amount in [('5PDBLE',6000),('5PTRPL',4500)]:
            rows.append(unit(suffix,source='usc_housing',sourceId='troy-hall:'+suffix,beds=None,
                unitSpecs='Two-bedroom '+('double' if suffix=='5PDBLE' else 'triple'),isRoom=True,priceBasis='person',rent=None,
                recordType='university',catalogRate={'amount':amount,'period':'semester'},description=''))
        c=catalog(rows);full=next(x for x in c['configurations'] if x['support']=='explicit_catalog')
        self.assertEqual(full['pattern'],[2,3]);self.assertEqual(full['bedrooms'],2)
        q={'members':[{'id':str(i),'privacy':'shared'} for i in range(5)],'bedrooms':2,'period':'semester'}
        out=search_catalog(c,q)['results'][0]
        self.assertEqual(sorted(p['rentLowCents'] for p in out['members']),[450000]*3+[600000]*2)
        q=request(period='semester',includeUnknownPrices=True)
        self.assertTrue(all(x['rent'] is None for x in search_catalog(c,q)['results']))

    def test_provider_fallback_keeps_operator_prices(self):
        c=catalog(self.usc_pair());q=request(period='semester',bathrooms=2,includeUnknownBathrooms=True,includePossible=False)
        q['split']={'method':'equal_people','providerFallback':True}
        out=search_catalog(c,q)['results'][0]
        self.assertEqual([m['rentLowCents'] for m in out['members']],[850000,690000,690000])
        self.assertEqual(out['splitApplied'],'provider')
        # Whole-unit rent still honours the even split.
        out=search_catalog(catalog([unit()]),request(split={'method':'equal_people','providerFallback':True}))['results'][0]
        self.assertEqual([m['rentLowCents'] for m in out['members']],[140000]*3);self.assertEqual(out['splitApplied'],'equal_people')

    def test_layout_filter_and_facets(self):
        c=catalog([unit(),unit('three',beds=3,baths=2,rent=5100,buildingId='other')])
        q=request(members=[{'id':'a'},{'id':'b'},{'id':'c'}]);q.pop('bedrooms');q.pop('bathrooms')
        out=search_catalog(c,q);shapes={tuple(x['pattern']) for x in out['layouts']}
        self.assertEqual(shapes,{(1,2),(1,1,1)})
        only=search_catalog(c,dict(q,layout=[2,1]))
        self.assertTrue(only['results']);self.assertTrue(all(sorted(x['pattern'])==[1,2] for x in only['results']))
        self.assertEqual({tuple(x['pattern']) for x in only['layouts']},shapes)
        for bad in [[1,1],[0,3],'1,2']:
            with self.subTest(layout=bad),self.assertRaises(ValueError):validate(dict(q,layout=bad))

    def test_collapse_returns_one_option_per_property(self):
        c=catalog([unit(),unit('b',rent=4400),unit('three',beds=3,baths=2,rent=5100,buildingId='other')])
        q=request(members=[{'id':'a'},{'id':'b'},{'id':'c'}]);q.pop('bedrooms');q.pop('bathrooms')
        full=search_catalog(c,q);out=search_catalog(c,dict(q,collapse='building',limit=400))
        self.assertEqual(len(out['results']),len({x['buildingId'] for x in full['results']}))
        self.assertEqual(out['matchedBuildings'],2);self.assertEqual(out['matchedConfigurations'],full['matchedConfigurations'])
        here=next(x for x in out['results'] if x['buildingId']=='building')
        self.assertEqual(here['buildingMatches'],sum(x['buildingId']=='building' for x in full['results']))
        self.assertIn([1,2],here['buildingLayouts'])
        with self.assertRaises(ValueError):validate(dict(q,collapse='city'))
        with self.assertRaises(ValueError):validate(dict(q,limit=400))

    def test_whole_unit_additional_occupant_fee_is_not_lost(self):
        r=unit(source='buildium',description='Rental amount is based on one person per sleeping room. Additional occupants, if allowed, increase the rent by $300 per additional person.')
        out=search_catalog(catalog([r]),request())['results'][0]
        self.assertEqual([p['rentLowCents'] for p in out['members']],[210000,120000,120000])
        self.assertEqual(out['rent']['fullRentLowCents'],450000)
        r['description']='Each additional person $200.00'
        self.assertFalse(search_catalog(catalog([r]),request())['results'])

if __name__=='__main__':unittest.main()
