"""Regression checks for parcel matching, rate periods and incomplete floor plans."""
import json,os,sys,unittest
sys.path.insert(0,os.path.dirname(__file__))
from unittest.mock import patch
import address
from occupancy import analyze
from location import Locator
from estimate import Estimator
import adapters.usc_housing as usc
ROOT=os.path.join(os.path.dirname(__file__),'..')
class PrecisionTests(unittest.TestCase):
    def test_neighbour_number_is_not_a_parcel_match(self):
        p={'APN':'test','SitusAddress':'1200 W 30TH ST'}
        with patch.object(address,'_IDX',{'30th st':[(1200,p)]}):
            self.assertIsNone(address.match_parcel('1202 W 30th St'))
            self.assertEqual(address.match_parcel('1200 W 30th St #4')['APN'],'test')
    def test_explicit_county_address_range(self):
        p={'APN':'test','SitusAddress':'1200-1206 W 30TH ST'}
        with patch.object(address,'_IDX',{'30th st':[(1200,p)]}):
            self.assertEqual(address.match_parcel('1204 W 30th St')['APN'],'test')
            self.assertIsNone(address.match_parcel('1205 W 30th St'))
    def test_incomplete_floor_plan_does_not_set_capacity(self):
        result=analyze({'beds':4,'sqft':1600},[{'label':'Bedroom','sqft':145}])
        self.assertNotEqual(result['confidence'],'floorplan')
        self.assertTrue(result['needsVerification'])
        self.assertGreaterEqual(result['real']['max'],result['real']['min'])
    def test_studio_does_not_hold_zero_people(self):
        r=analyze({'beds':0,'sqft':400})
        self.assertGreaterEqual(r['real']['max'],1)
    def test_stated_max_remains_authoritative(self):
        r=analyze({'beds':2,'description':'Maximum occupancy 4'},[{'label':'Bedroom','sqft':110}])
        self.assertEqual(r['real']['max'],4)
        self.assertEqual(r['confidence'],'stated')
    def test_private_room_prices_do_not_estimate_shared_beds(self):
        rows=[{'rent':2000+i*100,'isRoom':True,'roomType':'private','priceBasis':'room','url':'https://example.com','source':'test'} for i in range(8)]
        e=Estimator(rows,{'zip':{}})
        self.assertIsNone(e.room_estimate('shared','bed'))
        self.assertIsNotNone(e.room_estimate('private','room'))
    def test_estimates_weight_each_property_once(self):
        rows=[]
        for apn,rents in [('a',[1000]*40),('b',[3000]),('c',[3200]),('d',[3400])]:
            rows.extend({'rent':rent,'isRoom':False,'priceBasis':'unit','beds':2,'apn':apn,'address':'1200 W 30th St','url':'https://example.com','source':'test'} for rent in rents)
        estimate=Estimator(rows,{'zip':{}}).unit(2)
        self.assertEqual(estimate['comps'],4)
        self.assertEqual(estimate['mid'],3100)
    def test_university_catalog_preserves_billing_period(self):
        rows=[r for r in json.load(open(os.path.join(ROOT,'public/data/listings.json')))['listings'] if r['source']=='usc_housing']
        self.assertGreater(len(rows),100)
        for r in rows:
            self.assertIsNone(r['rent'])
            self.assertIn(r['catalogRate']['period'],('semester','month','contract'))
            self.assertEqual(r['status'],'catalog')
    def test_county_geometry_is_complete_and_closed(self):
        data=json.load(open(os.path.join(ROOT,'data/parcel_shapes.geojson')))
        ids={r['APN'] for r in json.load(open(os.path.join(ROOT,'data/raw/parcels.json')))}
        self.assertEqual({f['id'] for f in data['features']},ids)
        for f in data['features']:
            ps=[f['geometry']['coordinates']] if f['geometry']['type']=='Polygon' else f['geometry']['coordinates']
            for poly in ps:
                for ring in poly:self.assertEqual(ring[0],ring[-1])
    def test_boundary_keeps_street_vertices(self):
        f=json.load(open(os.path.join(ROOT,'data/dps_zone.geojson')))
        ring=f['geometry']['coordinates'][0]
        self.assertGreater(len(ring),300)
        self.assertEqual(ring[0],ring[-1])
    def test_verified_location_uses_county_center(self):
        p=address.match_parcel('1189 W 29th St')
        loc=Locator();r=loc.apply({'address':'1189 W 29th St #10','lat':0,'lng':0})
        self.assertEqual(r['apn'],p['APN']);self.assertEqual(r['lat'],p['CENTER_LAT'])
        self.assertTrue(r['locationEvidence']['verifiedParcel'])
if __name__=='__main__':unittest.main()
