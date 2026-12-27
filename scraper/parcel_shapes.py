"""Download actual county parcel geometry, keyed by APN; never fabricate lot outlines."""
import json, os, sys, urllib.parse, datetime
sys.path.insert(0, os.path.dirname(__file__))
from net import get_json
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
URL = 'https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0/query'

def build(log=print):
    parcels = json.load(open(os.path.join(ROOT, 'data/raw/parcels.json')))
    wanted = {p['APN'] for p in parcels}
    features = []
    # Query exact APNs so the published parcel set matches the assessed records.
    ids = sorted(wanted)
    for start in range(0, len(ids), 50):
        quoted = ','.join("'%s'" % a for a in ids[start:start+50])
        q = {'where': 'APN in (' + quoted + ')', 'outFields':'APN,SitusAddress',
             'returnGeometry':'true', 'outSR':'4326', 'f':'json'}
        d = get_json(URL+'?'+urllib.parse.urlencode(q), cache_hours=24*30, timeout=120)
        if d.get('error'): raise RuntimeError(str(d['error']))
        for f in d.get('features', []):
            a=f['attributes']; rings=f.get('geometry',{}).get('rings',[])
            if not rings: continue
            # Esri rings use clockwise shells and counterclockwise holes. A single
            # parcel may contain multiple shells, so preserve each and its holes.
            def area(r): return sum(r[i][0]*r[i+1][1]-r[i+1][0]*r[i][1] for i in range(len(r)-1))/2
            shells=[r for r in rings if area(r)<0]; holes=[r for r in rings if area(r)>=0]
            if not shells: shells=rings; holes=[]
            from geo import _pip
            polys=[]
            for shell in shells:
                polys.append([[[round(x,7),round(y,7)] for x,y in shell]] +
                             [[ [round(x,7),round(y,7)] for x,y in h] for h in holes if _pip(h[0][0],h[0][1],shell)])
            geom={'type':'Polygon','coordinates':polys[0]} if len(polys)==1 else {'type':'MultiPolygon','coordinates':polys}
            features.append({'type':'Feature','id':a['APN'],'properties':{'apn':a['APN'],'address':a.get('SitusAddress')},'geometry':geom})
        log('Parcel geometry %s/%s (%s shapes)' % (min(start+50,len(ids)),len(ids),len(features)),flush=True)
    obj={'type':'FeatureCollection','features':features,'metadata':{'source':URL.rsplit('/query',1)[0],
         'retrieved':datetime.datetime.now().isoformat(timespec='seconds'),'precision':'County assessor tax parcels, not a boundary survey',
         'missingApns':sorted(wanted-{f['id'] for f in features})}}
    path=os.path.join(ROOT,'data/parcel_shapes.geojson')
    with open(path+'.tmp','w') as out: json.dump(obj,out,separators=(',',':'))
    os.replace(path+'.tmp',path)
    import shutil
    shutil.copy(path,os.path.join(ROOT,'public/data/parcels.geojson'))
    return obj

if __name__=='__main__': build()
