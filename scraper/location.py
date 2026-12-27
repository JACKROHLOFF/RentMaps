"""Explain every parcel association; approximate coordinates never masquerade as exact addresses."""
import json,os,math
from address import match_parcel,parse
from geo import in_poly,load_zone,_pip
ROOT=os.path.join(os.path.dirname(__file__),'..')
class Locator:
    def __init__(self):
        p=json.load(open(os.path.join(ROOT,'data/raw/parcels.json'))); self.parcels={x['APN']:x for x in p}
        self.registry=json.load(open(os.path.join(ROOT,'data/large_buildings.json')))
        self.zone=load_zone()
        from quality import address_index
        self.address_points=address_index()
        try:self.shapes=json.load(open(os.path.join(ROOT,'data/parcel_shapes.geojson')))['features']
        except FileNotFoundError:self.shapes=[]
        self.boxes=[]
        for f in self.shapes:
            polys=[f['geometry']['coordinates']] if f['geometry']['type']=='Polygon' else f['geometry']['coordinates']
            for poly in polys:
                ring=poly[0];xs=[x for x,y in ring];ys=[y for x,y in ring]
                self.boxes.append((min(xs),min(ys),max(xs),max(ys),poly,f['id']))
    def apply(self,r):
        p=match_parcel(r.get('address')); method='exact-address' if p else None
        if not p and r.get('buildingAddress'):
            p=match_parcel(r['buildingAddress'])
            if p:method='operator-building-address'
        apns=[]
        if not p and parse(r.get('address'))[0]==parse(r.get('propertyName'))[0]:
            candidate=match_parcel(r.get('propertyName'))
            if candidate:p=candidate;method='operator-building-address'

        if not p:
            name=(r.get('propertyName') or '').lower()
            reg=next((b for b in self.registry if b.get('name') and len(b['name'])>5 and b['name'].lower() in name),None)
            if reg:
                apns=[a for a in reg.get('apns',[]) if a in self.parcels]
                if apns:p=self.parcels[apns[0]];method='building-registry'
        if p:
            r['apn']=p['APN'];r['lat']=p['CENTER_LAT'];r['lng']=p['CENTER_LON']
            r['parcelApns']=apns or [p['APN']]
            r['locationEvidence']={'method':method,'label':'Exact county situs match' if method=='exact-address' else 'Operator building address matched to county situs' if method=='operator-building-address' else 'Named building matched to county parcel registry',
                'parcelAddress':p.get('SitusAddress'),'sourceUrl':'https://portal.assessor.lacounty.gov/parceldetail/'+p['AIN'],'verifiedParcel':True}
        else:
            r['apn']=None;r['parcelApns']=[]
            x,y=r.get('lng'),r.get('lat');match=None
            if x is not None and y is not None:
                for left,bottom,right,top,poly,apn in self.boxes:
                    if left<=x<=right and bottom<=y<=top and _pip(x,y,poly[0]) and not any(_pip(x,y,h) for h in poly[1:]):match=apn;break
            r['locationEvidence']={'method':'approximate','label':'Source coordinate; county address not verified','candidateApn':match,'verifiedParcel':False}
            from quality import county_match
            county_match(r,self.address_points)
        from usc_details import apply_map_location
        apply_map_location(r)
        if r.get('lat') is not None:
            r['locationEvidence']['insidePatrolBoundary']=in_poly(r['lng'],r['lat'],self.zone,buffer_m=0)
        return r
