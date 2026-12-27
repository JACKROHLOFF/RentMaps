"""Gateway rates belong to residents/bedrooms, not a pooled apartment rent."""
import unittest
from .catalog import build_catalog
from .search import search_catalog

def offers(plan='2b', bedrooms=2, shared=1107, private=2207):
    return [dict(id=plan+kind,source='gateway',sourceId=plan+':'+kind,buildingId='gateway',
        propertyName='University Gateway',address='3335 S Figueroa St',beds=bedrooms,baths=bedrooms,
        sourceUrl='https://www.livegw.com/floor-plans/',url='https://www.livegw.com/floor-plans/',
        description='',unitSpecs=plan,recordType='floorplan',isRoom=True,priceBasis='person',roomType=kind,
        rent=None,publishedRate={'amount':amount,'period':'installment','billingPeriod':'month','basis':'person',
            'billingSourceUrl':'https://www.livegw.com/faq/'},
        floorplanPricing={'id':plan,'name':plan,'bedrooms':bedrooms,'roomType':kind,
            'occupantsPerRoom':size,'leaseLabel':'Fall 2027'})
        for kind,amount,size in [('shared',shared,2),('private',private,1)]]

class GatewayTests(unittest.TestCase):
    def catalog(self,rows=None):return build_catalog(rows or offers(),'test',fee_facts=[],overrides=[])
    def query(self,privacy,**kw):
        q=dict(members=[{'id':str(i),'privacy':p} for i,p in enumerate(privacy)],period='month',
            buildingId='gateway',includePossible=True,split={'method':'provider'})
        q.update(kw);return q
    def result(self,privacy,**kw):return search_catalog(self.catalog(),self.query(privacy,**kw))['results'][0]
    def test_three_people_one_private_and_one_double(self):
        r=self.result(['private','shared','shared'])
        self.assertEqual(r['pattern'],[1,2])
        self.assertEqual([m['rentLowCents'] for m in r['members']],[220700,110700,110700])
        self.assertEqual(r['rent']['fullRentLowCents'],442100)
        self.assertEqual(r['rent']['billingKind'],'monthly_installment')
        self.assertIsNone(r['unitIdentity'])
        self.assertEqual(r['availability']['kind'],'floorplan_group_booking_unconfirmed')
        self.assertTrue(any('booked together' in t for t in r['requirements']))
    def test_four_people_pay_shared_rate_each(self):
        r=self.result(['shared']*4)
        self.assertEqual(r['pattern'],[2,2]);self.assertEqual([m['rentLowCents'] for m in r['members']],[110700]*4)
    def test_two_own_rooms_use_two_private_rates(self):
        r=self.result(['private']*2)
        self.assertEqual(r['pattern'],[1,1]);self.assertEqual([m['rentLowCents'] for m in r['members']],[220700]*2)
    def test_two_sharing_pay_per_person_without_halving_again(self):
        r=self.result(['shared']*2,layout=[2])
        self.assertEqual([m['rentLowCents'] for m in r['members']],[110700]*2)
        self.assertEqual(r['scope'],'room')
    def test_privacy_and_individual_budgets_cannot_be_averaged(self):
        q=self.query(['private','shared','shared'])
        for m in q['members']:m['rentBudgetCents']=150000
        self.assertFalse(search_catalog(self.catalog(),q)['results'])
        q['members'][0]['rentBudgetCents']=230000
        self.assertTrue(search_catalog(self.catalog(),q)['results'])
        q['split']={'method':'equal_people','providerFallback':True}
        r=search_catalog(self.catalog(),q)['results'][0]
        self.assertEqual([m['rentLowCents'] for m in r['members']],[220700,110700,110700])
    def test_never_mix_classic_and_renovated_or_claim_five_fit(self):
        c=self.catalog(offers()+offers('renovated',shared=1237,private=5407))
        self.assertFalse(search_catalog(c,self.query(['shared']*5))['results'])
        for conf in c['configurations']:
            self.assertLessEqual(len({oid.removesuffix('private').removesuffix('shared') for oid in conf['offerIds']}),1)
        rows=search_catalog(c,self.query(['private','shared','shared']))['results']
        self.assertEqual({r['rent']['fullRentLowCents'] for r in rows},{442100,788100})
    def test_one_bedroom_cannot_house_two_private_room_residents(self):
        c=self.catalog(offers('1b',1,1657,3307))
        self.assertFalse(search_catalog(c,self.query(['private']*2))['results'])
        r=search_catalog(c,self.query(['shared']*2))['results'][0]
        self.assertEqual([m['rentLowCents'] for m in r['members']],[165700]*2)
    def test_unverified_payment_schedule_is_not_monthly(self):
        rows=offers()
        for r in rows:r['publishedRate'].pop('billingPeriod')
        self.assertFalse(search_catalog(self.catalog(rows),self.query(['shared']*4))['results'])

if __name__=='__main__':unittest.main()
