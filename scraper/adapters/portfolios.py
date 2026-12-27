"""Collect full operator portfolios alongside their separately collected vacancies.

Sitemaps and public indexes are re-read each refresh; this is not a fixed list of
building addresses. Each source fails independently and retains its last snapshot.
"""
import json, os, re
from extract import text_of
from ._portfolio import read, links, sitemap, property_record

ROOT=os.path.join(os.path.dirname(__file__),'..','..')
SOURCES={
    'partners':('Trojan Partners Management','https://trojanpartnersmgmt.com',None),
    'scsh':('SC Student Housing','https://www.southerncalstudenthousing.com',r'^/(?:the-|studio-|dee-jay|st-james|south-budlong|walton|[0-9])'),
    'nova':('NOVA Student Housing','https://www.novastudenthousing.com',r'/property/'),
    'trojan':('Trojan Buildings','https://www.trojanbuildings.com',r'^/(?:ellendale-trojan|queen-anne-townhomes|trojan-(?:plaza|place-on-shrine|spaces|terrace))$'),
    'orion':('Orion Housing','https://www.orionhousing.com',None),
    'mosaic':('Mosaic Student Communities','https://livewithmosaic.com',r'^/detail/'),
    'fredleeds':('Fred Leeds Properties','https://flpm-usc.com',r'/properties/'),
}

def urls_for(key,base,pattern):
    if key=='partners':return [base+'/properties/']
    if key=='nova':return sitemap(base,pattern)
    if key=='orion':
        b=read(base+'/our-properties')
        # The Near USC section ends before West Adams. Do not collect the
        # landlord's office, external websites, or construction projects.
        section=b.split('id="NEARUSC"',1)[-1]
        # Public property links use these prefixes; final location is zone checked.
        return links(section,base,r'^/(?:orion-|1408-jefferson|2323-scarff|1440-jefferson|2657-budlong)')
    index='/vacancies' if key=='mosaic' else '/'
    body=read(base+index)
    return list(dict.fromkeys(u.rstrip('/')+'/' if key=='fredleeds' else u for u in links(body,base,pattern)))

def scoped_text(key,body):
    t=text_of(body)
    if key=='nova':return t.split('PROPERTY DETAILS',1)[-1].split('Contact Us',1)[0]
    if key=='orion':return t.split('Tenant Portal',1)[-1].split('Send A Message',1)[0]
    if key=='mosaic':return t.split('Pay Rent',1)[-1].split('View Property on Map',1)[0]
    return t

def collect(key,log):
    operator,base,pattern=SOURCES[key];out=[];errors=[]
    urls=urls_for(key,base,pattern)
    if not urls:raise ValueError(key+' returned no property links')
    for url in urls:
        try:
            body=read(url);text=scoped_text(key,body)
            address=None
            if key=='partners':
                for match in re.finditer(r'MANAGED\s+([^\n]+)\s+Los Angeles, CA (900\d{2})',text):
                    addr=match[1].strip()+', Los Angeles, CA '+match[2]
                    r=property_record('portfolios',operator,url,body,address=addr,text=addr+'\nPublic managed rental property catalog; private furnished bedrooms advertised at portfolio level. Specific room layout and availability unconfirmed.')
                    if r:
                        r['sourceId']=key+':'+re.sub(r'\W+','-',addr.lower());r['catalogOperator']=key;out.append(r)
                continue
            if key=='scsh':
                text=re.split(r'\bCONTACT\s*\n',text,maxsplit=1)[-1].split('More USC Student Housing',1)[0]
                text=re.sub(r'Str\s+eet','Street',text)
            if key=='mosaic':
                header=re.search(r'<h2\b[^>]*>\s*<a href="#mapsection">(.*?)</a>',body,re.S)
                if not header:raise ValueError('Mosaic property address header missing: '+url)
                address=re.sub(r'\s+',' ',text_of(header[1])).strip()
            if key=='nova' and '1289-w-36th' in url:
                title=re.search(r'<title>(.*?)</title>',body,re.S)
                if title:text=text_of(title[1])+'\n'+text
            if key=='fredleeds':
                header=re.search(r'<h1\b[^>]*>(.*?)</h1>',body,re.S)
                if not header:raise ValueError('Fred Leeds property title missing: '+url)
                address=text_of(header[1]).strip()+', Los Angeles, CA'
            if key=='orion' and re.search(r'In Progress|Coming Soon|Under Construction',text,re.I):continue
            row=property_record('portfolios',operator,url,body,address=address,text=text)
            if row:
                row['sourceId']=key+':'+row['sourceId'];row['catalogOperator']=key
                out.append(row)
        except Exception as exc:errors.append({'url':url,'error':str(exc)})
    # A failed detail must not silently erase known properties on a refresh.
    if errors:
        log('  portfolios:',key,len(errors),'pages need address/source review')
    return out,errors,len(urls)

def harvest(log=print):
    path=os.path.join(ROOT,'data/raw/portfolios.json')
    previous=json.load(open(path)) if os.path.exists(path) else []
    out=[];status={}
    for key in SOURCES:
        try:
            rows,errors,total=collect(key,log)
            failed={e['url'] for e in errors}
            rows.extend(dict(r,stale=True) for r in previous if r.get('catalogOperator')==key and r.get('url') in failed)
            out.extend(rows)
            status[key]={'pages':total,'records':len(rows),'errors':errors}
            log('  portfolios:',key,len(rows),'rental properties;',len(errors),'pages need review')
        except Exception as exc:
            saved=[dict(r,stale=True) for r in previous if r.get('catalogOperator')==key]
            log('  portfolios:',key,'FAILED:',str(exc),'; retaining',len(saved),'saved properties')
            out.extend(saved)
            status[key]={'records':len(saved),'errors':[{'error':str(exc)}]}
    if not out:raise ValueError('No operator portfolio could be collected')
    with open(os.path.join(ROOT,'data/raw/portfolio-status.json'),'w') as f:json.dump(status,f,indent=1)
    return out
