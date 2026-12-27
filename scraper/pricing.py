"""Source-labelled pricing evidence. Reference figures never become posted rent."""
import statistics,collections
from address import parse
def enrich(rows):
    def key(r):return (r.get('apn') or parse(r.get('address'))[:2],r.get('beds'),r.get('priceBasis') or 'unit')
    comps=collections.defaultdict(list)
    for r in rows:
        if r.get('rent') and not r.get('stale'):comps[key(r)].append(r)
    for r in rows:
        r['priceReferences']=[dict(v) for v in r.get('sourcePriceReferences',[])]
        if r.get('recordType')=='property' or r.get('priceBasisUnconfirmed') or r.get('priceExpired') or r.get('catalogRate') or r.get('publishedRate') or r.get('rent'):continue
        matches=comps[key(r)]
        if matches:
            # A matched-building comparable is an estimate, never an exact advertised quote.
            vals=sorted({x['rent'] for x in matches})
            r['estimate']={'low':min(vals),'mid':statistics.median(vals),'high':max(vals),'comps':len(matches),
                'method':'Posted offerings at the same parcel, bedroom count and rent basis; not a quote for this offering',
                'sources':[{'url':x['url'],'amount':x['rent'],'source':x['source']} for x in matches[:8]],'scope':'same-building'}
    return rows
