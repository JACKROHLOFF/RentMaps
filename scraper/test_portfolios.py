"""Coverage regressions: full portfolios, distinct units, and source scope."""
import os,sys,unittest
from unittest.mock import patch
sys.path[:0]=[os.path.dirname(__file__),os.path.join(os.path.dirname(__file__),'..')]
from adapters import alumni,portfolios,_portfolio
from refresh import dedupe
from housing_configurations.catalog import build_catalog

class PortfolioTests(unittest.TestCase):
    def test_property_address_does_not_join_adjacent_headings(self):
        text='2703 Hoover Street\n2703 S Hoover Street\nLos Angeles, CA'
        self.assertEqual(_portfolio.ADDRESS.search(text)[0],'2703 Hoover Street')

    def test_property_address_accepts_operator_abbreviations(self):
        self.assertEqual(_portfolio.ADDRESS.search('2623 Monmouth Av, Los Angeles')[0],'2623 Monmouth Av')

    def test_phone_corrupted_address_is_not_geocoded(self):
        with patch.object(_portfolio,'locate') as locate:
            with self.assertRaisesRegex(ValueError,'No property address'):
                _portfolio.property_record('test','Landlord','https://example.com/broken','',
                    text='PROPERTY DETAILS\n(213) 555-0100 W. 29th Street, Los Angeles, CA')
            locate.assert_not_called()

    def test_property_catalog_does_not_invent_unit_or_vacancy(self):
        with patch.object(_portfolio,'locate',return_value=(34.03,-118.285,'parcel')):
            r=_portfolio.property_record('test','Landlord','https://example.com/house','',
                text='2703 S Hoover Street, Los Angeles, CA\n13 Bed Spaces $1000')
        self.assertEqual(r['recordType'],'property')
        self.assertIsNone(r['beds']);self.assertIsNone(r['rent']);self.assertIsNone(r['available'])
        self.assertEqual(r['availabilityEvidence']['certainty'],'unconfirmed')

    def test_distinct_units_at_same_address_and_price_survive(self):
        a={'source':'first','sourceId':'orion:1','address':'668 W 28th St','beds':2,'rent':2900}
        b=dict(a,sourceId='orion:2')
        self.assertEqual(len(dedupe([a,b,dict(a)])),2)

    def test_cross_source_syndication_copy_is_collapsed(self):
        a={'source':'first','sourceId':'1','address':'668 W 28th St','beds':2,'rent':2900}
        self.assertEqual(len(dedupe([a,dict(a,source='second')])),1)

    def test_full_alumni_pagination_is_followed(self):
        pages={alumni.BASE+'/locations':'<a href="/properties/a">A</a><a href="?test_page=2" class="w-pagination-next">Next</a>',
            alumni.BASE+'/locations?test_page=2':'<a href="/properties/b">B</a>'}
        with patch.object(alumni,'read',side_effect=lambda u:pages[u]):
            self.assertEqual(alumni.property_urls(),[alumni.BASE+'/properties/a',alumni.BASE+'/properties/b'])

    def test_alumni_rate_is_reference_and_occupancy_tiers_stay_distinct(self):
        body='<h1>House</h1><h2>2633 S Hoover St, Los Angeles, CA</h2>About This Location'+''.join(
            '<div class="w-dyn-item"><div>'+v+'</div></div>' for v in ['Studio for 1','Studio for 2'])+''.join(
            '<div class="card-price-text">'+v+'</div>' for v in ['$1,700','$1,800'])+'Resident Managers Description Now Pre-leasing for 2024/2025'
        with patch.object(_portfolio,'locate',return_value=(34.03,-118.285,'parcel')):
            rows=alumni.parse_property('https://www.alumnimgt.net/properties/house',body)
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r['rent'] is None and r['available'] is None for r in rows))
        self.assertEqual([r['sourcePriceReferences'][0]['amount'] for r in rows],[1700,1800])
        self.assertNotEqual(rows[0]['sourceId'],rows[1]['sourceId'])

    def test_property_catalog_is_not_a_bookable_configuration(self):
        r={'id':'property','source':'test','recordType':'property','beds':9,'address':'House'}
        catalog=build_catalog([r],'2026-11-04',fee_facts=[],overrides=[])
        self.assertEqual(catalog['offers'],[])
        self.assertEqual(catalog['configurations'],[])

    def test_mosaic_uses_property_header_not_other_addresses(self):
        body='<h2><a href="#mapsection">1144 W 28th Street<br>Los Angeles, CA 90007</a></h2>'
        body+='<p>2703 S Hoover Street, Los Angeles, CA</p>'
        with patch.object(portfolios,'urls_for',return_value=['https://livewithmosaic.com/detail/test']), \
                patch.object(portfolios,'read',return_value=body),patch.object(_portfolio,'locate',return_value=(34.029,-118.285,'parcel')):
            rows,errors,_=portfolios.collect('mosaic',lambda *a:None)
        self.assertFalse(errors);self.assertTrue(rows[0]['address'].startswith('1144 W 28th'))

if __name__=='__main__':unittest.main()
