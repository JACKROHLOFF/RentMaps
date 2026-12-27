"""Build the USC DPS UPC patrol-zone polygon from the street-by-street boundary
published at https://dps.usc.edu/patrol/ by intersecting OSM street ways."""
import json, os, sys, math, heapq
sys.path.insert(0, os.path.dirname(__file__))
from net import TOOL_UA, post_form

ROUTE = [  # (street A, street B) for each vertex, in DPS's published order
    ("Vermont Avenue", "Exposition Boulevard"),
    ("Exposition Boulevard", "Normandie Avenue"),
    ("Normandie Avenue", "West Adams Boulevard"),
    ("West Adams Boulevard", "South Vermont Avenue"),
    ("South Vermont Avenue", "West 22nd Street"),
    ("West 22nd Street", "South Hoover Street"),
    ("South Hoover Street", "West Washington Boulevard"),
    ("West Washington Boulevard", "South Grand Avenue"),
    ("South Grand Avenue", "West Jefferson Boulevard"),
    ("West Jefferson Boulevard", "South Hill Street"),
    ("South Hill Street", "West 37th Street"),
    ("West 37th Street", "South Grand Avenue"),
    ("South Grand Avenue", "West 39th Street"),
    ("West 39th Street", "South Figueroa Street"),
    ("South Figueroa Street", "West Martin Luther King Junior Boulevard"),
    ("West Martin Luther King Junior Boulevard", "South Vermont Avenue"),
]
BBOX = (33.995, -118.31, 34.05, -118.26)
OVERPASS = "https://overpass-api.de/api/interpreter"

def norm(n):
    n = n.lower().replace("junior", "jr").replace(".", "")
    for p in ("west ", "east ", "south ", "north "):
        if n.startswith(p): n = n[len(p):]
    for a, b in ((" avenue", " ave"), (" boulevard", " blvd"), (" street", " st")):
        n = n.replace(a, b)
    return n.strip()

def fetch_ways():
    q = f"""[out:json][timeout:60];way["highway"]["name"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});out body;>;out skel qt;"""
    s, b, _ = post_form(OVERPASS, {"data": q}, timeout=120, ua=TOOL_UA)
    if s != 200: sys.exit(f"Overpass HTTP {s}: {b[:300]}")
    return json.loads(b)

def street_path(d, street, start_street, end_street):
    """Trace actual OSM street nodes, retaining bends between boundary intersections."""
    nodes={e['id']:(e['lon'],e['lat']) for e in d['elements'] if e['type']=='node'}
    by={}; ways={}
    for e in d['elements']:
        if e['type']!='way': continue
        for n in {norm(e['tags'].get(k,'')) for k in ('name','alt_name','old_name')} - {''}:
            by.setdefault(n,set()).update(e['nodes']); ways.setdefault(n,[]).append(e['nodes'])
    name=norm(street); starts=by[name]&by[norm(start_street)]; ends=by[name]&by[norm(end_street)]
    if not starts or not ends: raise RuntimeError('Missing boundary intersection: '+street)
    def dist(a,b):
        x,y=nodes[a]; xx,yy=nodes[b]
        return math.hypot((x-xx)*92300,(y-yy)*110540)
    graph={n:{} for n in by[name]}
    for w in ways[name]:
        for a,b in zip(w,w[1:]): graph[a][b]=graph[b][a]=dist(a,b)
    # Connect nearby carriageways at junctions; never bridge a missing street segment.
    ids=list(graph)
    for i,a in enumerate(ids):
        for b in ids[i+1:]:
            z=dist(a,b)
            if z<=25: graph[a][b]=graph[b][a]=z
    queue=[(0,n) for n in starts]; heapq.heapify(queue); best={n:0 for n in starts}; prev={}
    while queue:
        cost,n=heapq.heappop(queue)
        if cost!=best[n]:continue
        if n in ends:
            path=[n]
            while path[-1] in prev:path.append(prev[path[-1]])
            return [list(nodes[v]) for v in reversed(path)]
        for v,z in graph[n].items():
            q=cost+z
            if q<best.get(v,float('inf')):best[v]=q;prev[v]=n;heapq.heappush(queue,(q,v))
    raise RuntimeError('Disconnected street: '+street)

def main():
    cache=os.path.join(os.path.dirname(__file__),'..','data','raw','boundary-streets.json')
    if os.path.exists(cache):d=json.load(open(cache))
    else:
        d=fetch_ways();json.dump(d,open(cache,'w'))
    pts=[]
    for i,(a,b) in enumerate(ROUTE):
        next_a,next_b=ROUTE[(i+1)%len(ROUTE)]
        assert norm(b)==norm(next_a)
        segment=street_path(d,b,a,next_b)
        if pts:
            dx=(pts[-1][0]-segment[0][0])*92300;dy=(pts[-1][1]-segment[0][1])*110540
            if math.hypot(dx,dy)>60:raise RuntimeError('Boundary junction gap exceeds 60m')
        pts.extend(segment)
        print(b, len(segment),'street vertices',flush=True)
    pts.append(pts[0])
    out={'type':'Feature','properties':{'name':'USC DPS patrol area','source':'https://dps.usc.edu/patrol/',
         'geometrySource':'OpenStreetMap street centerlines','accuracy':'Reconstructed from the published USC street route; not an official survey',
         'searchEdgeBufferMeters':75},'geometry':{'type':'Polygon','coordinates':[pts]}}
    path=os.path.join(os.path.dirname(__file__),'..','data','dps_zone.geojson')
    json.dump(out,open(path,'w'),separators=(',',':'))
    import shutil
    shutil.copy(path,os.path.join(os.path.dirname(__file__),'..','public','data','dps_zone.geojson'))
    print('Boundary vertices:',len(pts))

if __name__=='__main__':main()
