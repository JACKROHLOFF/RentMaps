import os,sys,unittest
sys.path[:0]=[os.path.dirname(__file__),os.path.join(os.path.dirname(__file__),'..')]
from scraper.sharing import details
class SharingTests(unittest.TestCase):
 def test_private_room_price_is_one_room_not_entire_unit(self):
  x=details({'isRoom':True,'roomType':'private','priceBasis':'room','beds':4})
  self.assertEqual(x['bedroomsInUnit'],4);self.assertEqual(x['peopleCoveredByQuotedPrice'],1);self.assertIsNone(x['unitResidentCount'])
 def test_shared_room_does_not_invent_two_residents(self):
  x=details({'isRoom':True,'roomType':'shared','priceBasis':'room','beds':2})
  self.assertIsNone(x['peopleSharingOfferedBedroom']);self.assertIsNone(x['peopleCoveredByQuotedPrice'])
 def test_per_bed_price_covers_one_person_even_in_shared_room(self):
  x=details({'isRoom':True,'roomType':'shared','priceBasis':'bed','beds':2,'description':'2 people per bedroom'})
  self.assertEqual(x['peopleCoveredByQuotedPrice'],1);self.assertEqual(x['peopleSharingOfferedBedroom'],2)
 def test_gateway_room_schedule(self):
  x=details({'priceBasis':'person','isRoom':True,'roomType':'shared','beds':2,'floorplanPricing':{'occupantsPerRoom':2}})
  self.assertEqual(x['bedroomOccupancyPattern'],[2,2]);self.assertEqual(x['unitMaximumFromExplicitConfiguration'],4);self.assertEqual(x['peopleCoveredByQuotedPrice'],1)
 def test_usc_mixed_room_assignment_not_assigned_to_named_room(self):
  x=details({'sourceId':'troy:2B3P','catalogRate':{'amount':1},'beds':2})
  self.assertEqual(x['bedroomOccupancyPattern'],[1,2]);self.assertEqual(x['patternRoomAssignment'],'unspecified')
 def test_property_and_estimate_are_not_occupancy_evidence(self):
  x=details({'recordType':'property','beds':9,'occupancy':{'confidence':'legal','real':{'max':19}}})
  self.assertIsNone(x['unitMaximumFromExplicitConfiguration']);self.assertIsNone(x['peopleSharingOfferedBedroom'])
 def test_unit_price_covers_no_asserted_resident_count(self):
  self.assertIsNone(details({'priceBasis':'unit','beds':3})['peopleCoveredByQuotedPrice'])

class PortfolioScopeTests(unittest.TestCase):
 def test_catalog_text_preserves_string_for_new_operators(self):
  from scraper.adapters.portfolios import scoped_text
  for key in ('partners','orion'):
   self.assertIsInstance(scoped_text(key,'<p>123 Main Street</p>'),str)

class ExpiredOfferTests(unittest.TestCase):
 def test_explicit_past_end_date_withholds_current_quote(self):
  from scraper.sharing import enrich
  r={'description':'Only Available Until 07/20/2026. Rate increases later.','rent':1100,'priceBasis':'room','estimate':{'mid':1200},'url':'https://example.com/room'}
  enrich([r]);enrich([r])
  self.assertIsNone(r['rent']);self.assertNotIn('estimate',r);self.assertEqual(len(r['priceReferences']),1);self.assertEqual(r['priceReferences'][0]['amount'],1100)

if __name__=='__main__':unittest.main()
