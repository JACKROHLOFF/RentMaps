import unittest
from scraper.quality import county_match,enrich_prices
from scraper.address import parse


class QualityTests(unittest.TestCase):
    def point(self,ain='5055012018',direction='South'):
        return {'attributes':{'AIN':ain,'PreDir':direction,'FullAddress':'2817 S Orchard Ave','Source':'LA City'},'geometry':{'x':-118.289,'y':34.028}}

    def test_unicode_fraction_matches_documented_base_parcel(self):
        r={'address':'2817 ½ S Orchard Ave, Los Angeles, CA'}
        self.assertTrue(county_match(r,{parse('2817 S Orchard Ave')[:2]:[self.point()]}))
        self.assertEqual(r['apn'],'5055-012-018')

    def test_ambiguous_parcel_and_opposite_direction_are_not_resolved(self):
        key=parse('2817 S Orchard Ave')[:2]
        self.assertFalse(county_match({'address':'2817 S Orchard Ave'},{key:[self.point(),self.point('5055012019')]}))
        self.assertFalse(county_match({'address':'2817 N Orchard Ave'},{key:[self.point()]}))

    def test_ambiguous_amount_is_preserved_but_not_comparable(self):
        r={'source':'entrata','sourceId':'x','priceBasis':'unit','rent':1100,'rentText':'$1100','url':'https://example.com'}
        enrich_prices([r]);enrich_prices([r])
        self.assertIsNone(r['rent']);self.assertTrue(r['priceBasisUnconfirmed'])
        self.assertEqual(r['priceReferences'][0]['amount'],1100)
        self.assertEqual(len(r['priceReferences']),1)

    def test_private_studio_is_one_resident_whole_unit(self):
        r={'source':'entrata','sourceId':'entrata:x:301:Private','priceBasis':'unit','beds':0,'rent':2350,
           'rentText':'Private: base $2,350.00/mo; all-in installment $2,381.13/mo','url':'https://example.com',
           'occupancy':{'real':{'min':1,'typical':1,'max':2}}}
        enrich_prices([r]);enrich_prices([r])
        self.assertEqual(r['rent'],2350);self.assertNotIn('priceBasisUnconfirmed',r)
        self.assertEqual(r['occupancy']['real']['max'],1)

    def test_previously_withheld_private_price_is_restored(self):
        r={'source':'entrata','sourceId':'hub:1','priceBasis':'unit','beds':0,'rent':None,'priceBasisUnconfirmed':True,
           'rentText':'$3949/bed; space options: Private $3949',
           'priceReferences':[{'kind':'Advertised amount; unit/person basis unresolved','amount':3949.0}]}
        enrich_prices([r])
        self.assertEqual(r['rent'],3949.0);self.assertEqual(r['priceReferences'],[])

    def test_multi_option_or_larger_unit_stays_unconfirmed(self):
        for beds,text in ((0,'$878/bed; space options: Private $878, WF $2633'),(2,'Private: base $2,000.00/mo')):
            r={'source':'entrata','sourceId':'x','priceBasis':'unit','beds':beds,'rent':900,'rentText':text}
            enrich_prices([r])
            self.assertIsNone(r['rent']);self.assertTrue(r['priceBasisUnconfirmed'])

    def test_source_check_is_not_an_effective_date(self):
        r={'priceBasis':'unit','rent':2000,'checkedAt':'2026-11-01'}
        enrich_prices([r])
        self.assertEqual(r['priceFacts']['observedAt'],'2026-11-01')
        self.assertIsNone(r['priceFacts']['effectiveDate'])

    def test_property_range_never_becomes_unit_quote(self):
        r={'priceReferences':[{'kind':'Published property-wide rent range','amount':725,'high':6750,'basis':'unit'}]}
        enrich_prices([r])
        self.assertEqual(r['priceReferences'][0]['basis'],'unconfirmed')


if __name__=='__main__':unittest.main()
