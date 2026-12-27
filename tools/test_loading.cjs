const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const {comparisonQuote}=require('../public/modules/price-contract.js');
const root=require('node:path').join(__dirname,'..');
const old=JSON.parse(fs.readFileSync(root+'/public/data/listings.json')).listings;
const buildings=JSON.parse(fs.readFileSync(root+'/public/data/buildings.json')).buildings;
const thin=JSON.parse(fs.readFileSync(root+'/public/data/search.json'));
const {quotedBasis}=require('../public/modules/price-contract.js');
const source=['pricing','query','utilities','filters'].map(n=>fs.readFileSync(root+'/public/modules/'+n+'.js','utf8').replace(/^import [\s\S]*?from ["'][^"']+["'];/mg,'').replace(/^export \{[\s\S]*?\};/mg,'').replace(/^export (?=function|const)/mg,'')).join('\n');
function engine(rows,bs,index){
 const bm=new Map(bs.map(b=>[b.id,b]));
 for(const x of rows){x._b=bm.get(x.buildingId);x._text=index?[x.propertyName,x.operator,x.address,x.headline,x.unitSpecs,thin.searchTexts[x.searchId]||''].join(' ').toLowerCase():[x.propertyName,x.operator,x.address,x.headline,x.unitSpecs,(x.features||[]).join(' '),x.leaseTerm].join(' ').toLowerCase();}
 const elements=new Map(),context={S:{listings:rows,textTerms:[]},$:s=>{if(!elements.has(s))elements.set(s,{firstChild:{}});return elements.get(s);},Date,Set,Map,groupOn:()=>false,syncPlanFilters:()=>{},G:{status:'idle',members:[]},TEST_FILTERS:null,comparisonQuote,quotedBasis,PLACE_ALIASES:[],esc:String,fmt$:v=>'$'+v};
 vm.createContext(context);
 vm.runInContext(source+'\nreadFilters=()=>TEST_FILTERS;function renderList(){}function renderMap(){}function syncFilterUI(){}',context);
 return context;
}
const a=engine(old,buildings,false),b=engine(thin.listings,thin.buildings,true);
for(let i=0;i<old.length;i++)assert.deepEqual(JSON.parse(JSON.stringify(a.amen(old[i]))),JSON.parse(JSON.stringify(b.amen(thin.listings[i]))),'Amenity flags differ: '+old[i].id);
const defaults={records:'rental',period:'',people:null,beds:'',max:null,basis:'person',type:'',moveBy:'',walk:null,sort:'match'};
for(const change of [{},{people:4,beds:'2',max:1100,walk:15,moveBy:'2027-08-31'},{furnished:true},{parking:true,laundry:true},{pets:true},{records:'university',period:'semester',sort:'price'},{posted:true},{plan:true,tour:true},{safe:true},{verified:true}]){
 a.TEST_FILTERS=b.TEST_FILTERS={...defaults,...change};a.run();b.run();
 assert.deepEqual(Array.from(a.S.results,r=>r.x.id),Array.from(b.S.results,r=>r.x.id),'Search results changed: '+JSON.stringify(change));
}
for(const terms of [['polaris'],['1128','37th'],['laundry'],['pool'],['university','park'],['rooftop','elevator']]){
 a.S.textTerms=b.S.textTerms=terms;a.TEST_FILTERS=b.TEST_FILTERS=defaults;a.run();b.run();assert.deepEqual(Array.from(a.S.results,r=>r.x.id),Array.from(b.S.results,r=>r.x.id),'Term search changed: '+terms);
}
for(const index of thin.listings.slice(0,50)){const shard=JSON.parse(fs.readFileSync(root+'/public/'+thin.detailBase+index.detailShard+'.json'));assert.ok(shard[index.id].sharingDetails,'Full detail data missing');}
// Estimated utilities: the service breakdown sums to the amount added; a documented charge is billed per person.
for(const x of thin.listings.slice(0,400)){
 const u=b.utilAdd(x,{basis:'person',people:2});
 if(u&&u.state==='estimate')assert.equal(Object.values(u.partAdd).reduce((t,v)=>t+v,0),u.add,'Estimate parts must sum: '+x.id);
}
const trip=thin.listings.find(x=>x.id==='7106b52044b9');
if(trip){const u=b.utilAdd(trip,{basis:'person'});assert.equal(u.state,'charge');assert.equal(u.add,100);}
// Parser: property names are not dates, and symbolic caps set a budget.
{
 const p=b.parseQuery;
 const marks=p('Marks Tower');assert.equal(marks.moveBy,undefined);assert.deepEqual([...marks.terms],['marks','tower']);
 const lt=p('studio <1500');assert.equal(lt.max,1500);assert.equal(lt.beds,0);assert.equal(lt.terms.length,0);
 assert.equal(p('studio under 1500').max,1500);
 assert.equal(p('august 2027').moveBy,'2027-08-31');
 assert.equal(p('mar 15 2027').moveBy,'2027-03-15');
 assert.equal(p('sept 2027').moveBy,'2027-09-30');
 const walk=p('under 10 min walk');assert.equal(walk.max,undefined);assert.equal(walk.walk,10);
 assert.equal(p('<10 min').max,undefined);
 // Room-plan hints and the floor-plan checkbox no longer share one key.
 const both=p('2 people i want my own room floor plans');assert.equal(both.floorplan,true);assert.equal(both.plan.me,true);
 assert.equal(p('2 people i want my own room').floorplan,undefined);
}
console.log('Full and compact records agree; utilities and parser checks verified');
