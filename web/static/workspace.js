'use strict'
const $=id=>document.getElementById(id), q=s=>document.querySelector(s)
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const label=v=>String(v??'').replace(/[_-]/g,' ').replace(/^\w/,c=>c.toUpperCase())
const cut=(v,n=90)=>String(v??'').length>n?String(v).slice(0,n)+'…':String(v??'')
const date=(d,short=false)=>!d||isNaN(Date.parse(d))?'Date unknown':new Date(d).toLocaleString(undefined,short?{month:'short',day:'numeric'}:{month:'short',day:'numeric',year:'numeric',hour:'numeric',minute:'2-digit'})
const percent=(n,total)=>Number.isFinite(n)&&total?((100*n/total).toFixed(2)+'%'):'—'
const tone=s=>['running','queued','cancelling'].includes(s)?'live':['failed','blocked','cancelled','partial'].includes(s)?'issues':['succeeded','reviewed'].includes(s)?'done':'recorded'
const pill=s=>'<span class="pill '+tone(s)+'">'+esc(label(s||'recorded'))+'</span>'
const json=v=>JSON.stringify(v,null,2)
const pretty=v=>typeof v==='string'?v:json(v)
const raw=v=>'<pre>'+esc(pretty(v))+'</pre>'
const get=async(url,opt={})=>{
 const res=await fetch(url,{...opt,signal:AbortSignal.timeout(90000)})
 if(!res.ok)throw Error('Request failed ('+res.status+')')
 return res.json()
}
let sources={},warnings={},rows=[],active,run,loop=0,index=0,view='evidence',serial=0,loading=0
let target=new URLSearchParams(location.hash.slice(1)), follow=true,cap=80,revision=0
const current=()=>run?.loops?.[loop]?.steps||[]
const selected=()=>current()[index]
const route=()=>{if(active)history.replaceState(null,'','#'+new URLSearchParams({run:active.id,loop,step:index,view}))}
function filters(){
 const opts=(id,values)=>{let el=$(id),v=el.value;el.length=1;for(const x of values)el.add(new Option(x,x));el.value=values.includes(v)?v:''}
 opts('source',[...new Set(rows.map(r=>tree.groups.has(r.id)?'Campaign':r.kind).filter(Boolean))].sort())
 opts('machine',[...new Set(rows.filter(r=>r.kind==='Execution').map(r=>r.profile))].sort())
 const sel=$('campaignFilter'),old=sel.value
 sel.length=1
 for(const id of tree.groups.keys())sel.add(new Option(cut(tree.byId.get(id).title,75),id))
 sel.value=tree.groups.has(old)?old:''
 opts('profiles',[...new Set(rows.map(r=>r.profile).filter(Boolean))].sort())
 opts('years',[...new Set(rows.flatMap(r=>r.years||[r.last?.slice(0,4)]).filter(Boolean))].sort().reverse())
}
const coverageNames={journal:'Journal',external:'Externally executed',full:'Full workflow',planning:'Planning only',partial:'Partial workflow',historical:'Historical'}
const kindName=r=>tree.groups.has(r.id)?'Campaign':r.external?.length?'External results':({Study:'Standalone study',Archive:'Saved history',Plan:'Saved plan'}[r.kind]||r.kind)
const coverageHelp={journal:'Saved steps from a campaign journal.',external:'Linked measurements were collected outside the researcher. They are not a record of generated code execution.',full:'Research, ideation, implementation, execution, evaluation and director review are recorded.',planning:'Planning outputs are saved. No later work is recorded.',partial:'Only some workflow stages are confirmed.',historical:'The available records do not establish workflow coverage.'}
const coverageBadge=r=>tree.groups.has(r.id)?'<span title="'+coverageHelp[r.coverage||'historical']+'" class="coverage '+esc(r.coverage||'historical')+'">'+(coverageNames[r.coverage]||coverageNames.historical)+'</span>':''
function showOrigin(r){
 $('heading').querySelector('.objectIcon')?.remove()
 $('heading').insertAdjacentHTML('afterbegin',runIcon(r))
 const source=r.coverage==='journal'?'Campaign journal':({Campaign:'Research trace',Research:'Research trace',Archive:'Archive',Plan:'Planning archive',Study:'Study',Execution:'Execution queue',Trial:'Research trace'}[r.kind]||r.record?.source||r.kind)
 $('origin').innerHTML=coverageBadge(r)+'<span>Source · '+esc(source)+'</span>'
}
const glyphs={
 Campaign:'M5 4v12m0-6h5l5-6m-5 6 5 6',
 Execution:'M3 10a7 7 0 0 1 12-5l2 2m0-5v5h-5M17 10a7 7 0 0 1-12 5l-2-2m0 5v-5h5',
 Trial:'M7 2h6M8 2v6L3 17q0 1 1 1h12q1 0 1-1L12 8V2M6 12h8',
 Study:'M10 2l4 3-5 7-4-3zM12 8q8 4 1 10M3 18h14M3 14h6',
 Plan:'M10 3L6 9l-3 7m3-7 2 7m2-13 4 6-2 7m2-7 3 7',
 Archive:'M10 10c3-3 6 3 1 4C4 16 3 5 10 5c10 0 10 14 0 13C-1 17 0 2 10 2',
 Record:'M3 9l5-6 9 2-2 8-8 4'
}
const dots={
 Campaign:[[5,4],[5,16],[15,4],[15,16]],
 Plan:[[10,3],[6,9],[14,9],[3,16],[8,16],[12,16],[17,16]],
 Record:[[3,9],[8,3],[17,5],[15,13],[7,17]]
}
function objectIcon(kind){
 if(kind==='Campaign')return '<svg class="objectIcon" aria-hidden="true" width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2"><path d="'+glyphs.Campaign+'"/>'+dots.Campaign.map(([x,y])=>'<circle cx="'+x+'" cy="'+y+'" r="2"/>').join('')+'</svg>'
 if(!Object.hasOwn(glyphs,kind))kind='Record'
 const points=(dots[kind]||[]).map(([x,y])=>'<circle cx="'+x+'" cy="'+y+'" r="1.8"/>').join('')
 return '<svg class="objectIcon" aria-hidden="true" width="16" height="16" viewBox="0 0 20 20" fill="currentColor"><path d="'+glyphs[kind]+'" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'+points+'</svg>'
}
const runIcon=r=>objectIcon(tree.groups.has(r.id)||r.kind==='Research'?'Campaign':r.kind)
const navKey='researcher.navigation.v1'
let nav={all:false,open:{}}
try{const saved=JSON.parse(localStorage.getItem(navKey));if(saved?.open)nav=saved}catch{}
function saveNav(){try{localStorage.setItem(navKey,JSON.stringify(nav))}catch{}}
function groupRows(items){
 const byId=new Map(items.map(r=>[r.id,r])),groups=new Map()
 const standalone=[],unlinked=[]
 const campaigns=new Map()
 const scope=(r,id)=>id&&JSON.stringify([r.namespace||'',id])
 const register=(id,key)=>{
   if(!id||!key)return
   if(!campaigns.has(id))campaigns.set(id,new Set())
   campaigns.get(id).add(key)
 }
 for(const r of items){
   r.baseCoverage??=r.coverage||'historical'
   r.coverage=r.baseCoverage
   r.measurements=[]
   for(const id of r.campaign_ids||[])register(scope(r,id),r.id)
 }
 for(const r of items){
   r.destinations=[]
   for(const link of r.external||[]){
     const targets=[(r.namespace||'')+'history-'+link.archive,link.archive].filter(id=>byId.has(id)&&(!link.profile||byId.get(id).profile===link.profile))
     const saved=r.links?.find(x=>x.archive===link.archive&&(!link.profile||byId.get(x.id)?.profile===link.profile))
     if(!targets.length&&saved&&byId.has(saved.id))targets.push(saved.id)
     for(const id of targets.slice(0,1)){
       const parent=byId.get(id)
       parent.measurements.push({row:r,role:link.role})
       if(parent.coverage!=='full')parent.coverage='external'
     }
     if(targets.length){
       r.destinations.push({id:targets[0],role:link.role})
       register(scope(r,link.campaign_id),targets[0])
     }
   }
 }

 for(const r of items){
   const family=r.record?.family_key
   const matches=campaigns.get(scope(r,r.campaign_id))
   const trace=r.kind==='Archive'&&byId.get('history-'+r.id)
   const parent=trace?.id||r.parent||r.links?.find(x=>x.label==='Parent campaign')?.id||r.destinations[0]?.id||
     (matches?.size===1?[...matches][0]:null)||
     (family&&(byId.has('history-'+family)?'history-'+family:family))
   r.owner=byId.has(parent)?parent:null
   if(r.kind==='Execution'&&r.owner&&r.status==='succeeded'&&r.requestMode==='full'&&!r.external?.length){
     const owner=byId.get(r.owner)
     owner.measurements.push({row:r,role:'study'})
     if(owner.coverage!=='full')owner.coverage='external'
   }
   if(r.owner&&!groups.has(r.owner))groups.set(r.owner,[])
   if(r.owner)groups.get(r.owner).push(r)
 }
 for(const r of items){
   if(r.owner)continue
   if(['Campaign','Research'].includes(r.kind)||groups.has(r.id)||r.measurements.length){
     if(!groups.has(r.id))groups.set(r.id,[])
   }else if(['Study','Execution'].includes(r.kind))standalone.push(r)
   else unlinked.push(r)
 }
 return {groups,byId,standalone,unlinked}
}
let tree=groupRows([])
function runCard(r){
 const title=r.kind==='Trial'?String(r.title).replaceAll('_',' '):friendly(r.title)
 const selected=r.kind==='Trial'?active?.id===r.parent&&r.loop===loop&&r.step===index:active?.id===r.id
 return '<button class="run" data-id="'+esc(r.id)+'" aria-current="'+selected+'"><span class="line"><span class="kind">'+
  runIcon(r)+esc(kindName(r))+(r.number?' '+esc(r.number):'')+'</span>'+(coverageBadge(r)||'<time>'+date(r.last,true)+'</time>')+
  '</span><strong>'+esc(cut(title,110))+'</strong><span class="line"><span class="elide">'+esc(r.profile)+
  (r.count>1?' · '+r.count+' loops':'')+'</span>'+(tree.groups.has(r.id)?'<time>'+date(r.last,true)+'</time>':'')+pill(r.status)+'</span></button>'
}
function branch(id,title,count,body,expanded){
 const open=expanded?' open':''
 return '<details data-branch="'+esc(id)+'"'+open+'><summary>'+esc(title)+'<span class="count">'+count+'</span></summary>'+body+'</details>'
}
function treeHTML(hits,filtered){
 const keep=new Set(hits.map(r=>r.id)),show=r=>keep.has(r.id)
 const campaigns=[]
 for(const r of rows){
   const children=tree.groups.get(r.id)
   if(!children)continue
   const shortcuts=r.measurements.filter(x=>x.row.owner!==r.id&&show(x.row))
   const found=children.filter(show)
   if(!show(r)&&!found.length&&!shortcuts.length)continue
   const visible=filtered?found:children
   const trialOrder=(a,b)=>(a.number||Infinity)-(b.number||Infinity)
   const card=runCard(r)
   const expanded=filtered|| (nav.open[r.id]??(visible.some(x=>x.id===active?.id||tone(x.status)==='live')))
   const linked=shortcuts.map(({row:x,role})=>'<button class="runLink" data-id="'+esc(x.id)+'">'+(role==='review'?'Reviewed · ':'Linked · ')+esc(cut(friendly(x.title),64))+' ↗</button>').join('')
   const count=visible.length+shortcuts.length
   const childrenHTML=count?branch(r.id,'Runs & records',count,
     '<div class="children">'+visible.slice().sort(trialOrder).map(runCard).join('')+linked+'</div>',expanded):''
   campaigns.push('<div class="family">'+card+childrenHTML+'</div>')
 }
 const section=(key,name,items,body)=>branch(key,name,items.length,body||'<p>No matching entries</p>',
   filtered?!!items.length:nav.open[key]??(key!=='unlinked'||items.some(r=>r.id===active?.id)))
 const solo=tree.standalone.filter(show),other=tree.unlinked.filter(show)
 return section('campaigns','Campaigns',campaigns,campaigns.join(''))+
   section('standalone','Standalone runs',solo,solo.map(runCard).join(''))+
   section('unlinked','Unlinked records',other,other.map(runCard).join(''))
}
$('list').addEventListener('toggle',e=>{
 const el=e.target
 if(!el.isConnected||!el.dataset.branch||$('list').dataset.filtered==='true')return
 nav.open[el.dataset.branch]=el.open
 saveNav()
},true)
function setMode(all){nav.all=all;saveNav();cap=80;list();$('list').scrollTop=0}
$('allMode').onclick=()=>setMode(true)
$('treeMode').onclick=()=>setMode(false)
function list(){
 const search=$('filter').value.trim().toLowerCase(),year=$('years').value
 const profile=$('profiles').value
 const available=rows.some(r=>(!profile||r.profile===profile)&&Number.isFinite(r.record?.primary_metric_value))
 $('metricRange').hidden=!available
 const hits=rows.filter(r=>{
  const m=r.record,value=m?.primary_metric_value
  return (!$('machine').value||r.kind==='Execution'&&r.profile===$('machine').value)
   &&(!$('campaignFilter').value||(r.owner||r.id)===$('campaignFilter').value)
   &&(!$('source').value||(tree.groups.has(r.id)?'Campaign':r.kind)===$('source').value)&&(!$('status').value||tone(r.status)===$('status').value)
   &&(!$('profiles').value||r.profile===$('profiles').value)&&(!year||(r.years||[r.last?.slice(0,4)]).includes(year))
   &&(!$('multi').checked||r.count>1)&&(!available||!$('minMetric').value||Number.isFinite(value)&&value>=+$('minMetric').value)
   &&(!available||!$('maxMetric').value||Number.isFinite(value)&&value<=+$('maxMetric').value)
   &&[r.title,r.profile,r.id,r.subtitle,coverageNames[r.coverage],tree.byId.get(r.owner)?.title,...Object.values(m?.display_fields||{}),m?.experiment_id].join(' ').toLowerCase().includes(search)
 })
 $('count').textContent=hits.length
 const filtered=['filter','source','status','profiles','years','machine','campaignFilter','minMetric','maxMetric'].some(id=>$(id).value)||$('multi').checked
 $('treeMode').setAttribute('aria-pressed',!nav.all)
 $('allMode').setAttribute('aria-pressed',nav.all)
 const box=$('list'),offset=box.scrollTop
 box.dataset.filtered=filtered
 const byDate=(a,b)=>(Date.parse(b.last)||0)-(Date.parse(a.last)||0)
 const flat=()=>hits.sort(byDate).slice(0,cap).map(runCard).join('')+(hits.length>cap?'<button id="more">Show more runs</button>':'')
 const focused=box.contains(document.activeElement)?document.activeElement.dataset.id:null
 box.innerHTML=hits.length?(nav.all?flat():treeHTML(hits,filtered)):'<p>No matches. Try fewer filters.</p><button id="reset">Reset filters</button>'
 if(focused)box.querySelector('[data-id='+CSS.escape(focused)+']')?.focus({preventScroll:true})
 box.scrollTop=offset
 return hits
}
function merge(){
 const live=r=>r.status==='running'?2:tone(r.status)==='live'?1:0
 rows=Object.values(sources).flat().flatMap(r=>[r,...(r.trials||[])]).sort((a,b)=>live(b)-live(a)||(Date.parse(b.last)||0)-(Date.parse(a.last)||0))
 tree=groupRows(rows);if(active)showOrigin(active);filters();list();if(run){$('recordButton').hidden=!linked();if(loading===0)relationships()}
 $('alerts').innerHTML=Object.values(warnings).flat().map(w=>'<div class="warn">'+esc(w)+'</div>').join('')
 $('sync').textContent=loading?'Loading sources…':'Updated '+new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})
 const wanted=target.get('run'),match=rows.find(r=>r.id===wanted)
 if($('profiles').value&&!active){const first=list()[0];if(first)openRun(first,false);return}
 if(!active&&(match||!wanted&&rows.length||!loading&&rows.length)){
   if(wanted&&!match)$('alerts').innerHTML+='<div class="warn">The linked run was not found.</div>'
   openRun(match||rows[0],false,!!match)
 }else if(!loading&&!rows.length)$('heading').textContent='No runs available'
}
async function load(refresh=false){
 const rev=++revision
 const requests={workspace:'/workspace/runs',archive:'/runs'+(refresh?'?refresh=true':''),record:'/api/runs?limit=500'}
 loading=3;$('sync').textContent='Loading sources…'
 await Promise.all(Object.entries(requests).map(async([k,url])=>{
  try{
   const data=await get(url)
   if(rev!==revision)return
   warnings[k]=data.alerts||[]
   sources[k]=data.runs.map(r=>k==='workspace'?r:k==='archive'?{...r,kind:'Archive',status:'recorded'}:
     {id:'record-'+r.profile_name+'-'+r.record_id,title:(r.proposal_name==="pipeline run"?"":r.proposal_name)||r.title||r.research_direction||r.experiment_id||r.record_id,profile:r.profile_name,last:r.created_at,status:r.read_only||r.source==='pipeline_memory'?'recorded':'succeeded',kind:'Record',record:r})
  }catch(e){if(rev===revision)warnings[k]=[label(k)+' unavailable. Other sources remain accessible.']}
  finally{if(rev===revision){loading--;merge()}}
 }))
}
function linked(){
 if(active?.record)return active.record.read_only?null:active.record
 const group=run?.record_ids||[]
 return sources.record?.find(r=>r.profile===active?.profile&&group.includes(r.record.record_id))?.record
}
function showInspector(){return Inspector.open(linked()).catch(()=>{$('emptyState').textContent='Record unavailable. Refresh and try again.'})}
function fromRecord(r,bundle){
 const b=bundle.run
 const steps=(b.text_panels||[]).filter(p=>p.body).map(p=>({
    title:p.title,stage:p.title,status:'recorded',source:'Saved record · section order',
    summary:cut(p.body,460),state:{[p.title]:p.body},output:{[p.title]:p.body}
 }))
 const assets=bundle.backend.mongo.artifacts||[]
 if(assets.length)steps.push({title:'Stored artifacts',stage:'artifacts',status:'recorded',source:'Storage catalog',
    summary:assets.length+' files. Open record tools for storage links.',state:{artifacts:assets},
    output:Object.fromEntries(assets.map((a,i)=>[(i+1)+' · '+(a.file_name||a.artifact_type||'File'),a]))})
 if(!steps.length)steps.push({title:'Run summary',stage:'summary',status:'recorded',source:'Record',summary:'Saved record metadata',state:b.summary})
 return {id:r.id,title:r.title,profile:r.profile,loops:[{title:r.title,steps}]}
}
function headingText(title){
 const t=friendly(title)
 return t.length<=108?t:(t.match(/^.{18,107}?[.!?](?=\s)/)?.[0]||cut(t,105))
}
async function openRun(r,focus=true,deep=false){
 if(r.kind==='Trial'){
   target=new URLSearchParams({run:r.parent,loop:r.loop,step:r.step})
   return openRun(tree.byId.get(r.parent),focus,true)
 }
 if(!nav.all&&(focus||deep)){
   const section=tree.groups.has(r.id)||r.owner?'campaigns':tree.standalone.includes(r)?'standalone':'unlinked'
   nav.open[section]=true
   if(r.owner||tree.groups.has(r.id))nav.open[r.owner||r.id]=true
 }
 const n=++serial
 previewSerial++;$('preview').close();$('fileBody').replaceChildren()
 $('recordButton').hidden=$('askButton').hidden=true
 active=r;run=null;loop=index=0;view='evidence';follow=!deep
 $('inspector').hidden=$('ask').hidden=$('toolbar').hidden=$('pipeline').hidden=q('.journey').hidden=true
 $('copy').hidden=false;$('overview').innerHTML='';$('subtitle').textContent='Loading evidence…'
 $('heading').textContent=cut(friendly(r.title),148);showOrigin(r)
 $('question').value='';$('answer').textContent=''
 $('main').scrollTop=0;$('flow').replaceChildren();$('detail').replaceChildren()
 if(focus){document.body.classList.remove('browsing');$('heading').focus()}
 list()
 try{
 if(r.record){
   $('inspector').hidden=false;$('subtitle').textContent='';$('runView').style.display='none';$('emptyState').style.display='';$('emptyState').textContent='Loading record…'
   const bundle=r.record.read_only?await get('/api/runs/'+[r.profile,r.record.record_id].map(encodeURIComponent).join('/')):await showInspector()
   if(n!==serial)return
   if(!bundle)throw Error('Record unavailable')
   $('inspector').hidden=true
   run=fromRecord(r,bundle)
   index=deep?Math.min(Math.max(0,parseInt(target.get('step'))||0),current().length-1):0
   if(deep&&['changes','files','state'].includes(target.get('view')))view=target.get('view')
   render();return
 }
   const data=await get((r.kind==='Archive'?'/runs/':'/workspace/runs/')+encodeURIComponent(r.id))
   if(n!==serial)return
   run=data
   if(!Array.isArray(run.loops))throw Error('Missing loops')
   loop=deep?Math.max(0,Math.min(parseInt(target.get('loop'))||0,run.loops.length-1)):Math.max(0,run.loops.length-1)
   if(deep&&['changes','files','state'].includes(target.get('view')))view=target.get('view')
   index=deep?Math.min(Math.max(0,parseInt(target.get('step'))||0),current().length-1):latest()
   render()
 }catch(e){if(n===serial){run=null;$('inspector').hidden=true;$('subtitle').textContent='Could not load this run. Use Refresh to retry.'}}
}
function latest(){
 let i=current().findIndex(s=>s.status==='running'||s.status==='failed'||s.status==='queued')
 return i<0?Math.max(0,current().length-1):i
}
function relationships(){
 $('subtitle').querySelector('.relations')?.remove()
 const study=active.kind==='Study'
 const evidence=active.measurements||[]
 if(evidence.length){
   const buttons=evidence.map(({row:r,role})=>'<button data-related="'+esc(r.id)+'">'+
     (role==='review'?'Reviewed · ':role==='diagnostic'?'Diagnostics · ':'Results · ')+esc(friendly(r.title))+' ↗</button>').join('')
   $('subtitle').insertAdjacentHTML('beforeend','<div class="relations external"><strong>External results ('+evidence.length+')</strong> · Measured outside this workflow. Review links identify the campaign that assessed the results. They do not establish which code ran.<div>'+buttons+'</div></div>')
   return
 }
 const links=study?(active.links||[]).flatMap(x=>{
   if(!x.archive||!sources.archive?.some(a=>a.id===x.archive))return [x]
   return [x,{id:x.archive,label:x.label==='Study plan'?'Study campaign archive':'Review campaign archive'}]
 }):rows.filter(r=>r.links?.some(x=>x.id===active.id||x.archive===active.id)).map(r=>({id:r.id,label:friendly(r.title)}))
 for(const dest of active.destinations||[]){
   if(!links.some(x=>x.id===dest.id))links.push({id:dest.id,label:dest.role==='review'?'Review campaign':'Campaign'})
 }
 if(active.kind==='Execution'&&active.owner&&!links.length)links.push({id:active.owner,label:'Parent campaign'})
 if(!study&&!links.length&&active.kind!=='Plan')return
 const intro=active.external?.length?(active.external[0].role==='review'?'Externally executed · linked by the saved review, not a generated implementation. ':'Externally executed · linked from saved campaign artifacts. '):study?'Standalone experiment results. A director review recommends what to try next. It does not launch a follow-up.':
   active.kind==='Plan'?'Saved planning outputs only.':''
 const buttons=links.map(x=>'<button data-related="'+esc(x.id)+'">'+esc(x.label)+' ↗</button>').join('')
 $('subtitle').insertAdjacentHTML('beforeend','<div class="relations">'+intro+
   (study||active.kind==='Execution'?buttons||' No verified campaign link.':buttons?'<details><summary>Related studies ('+links.length+')</summary>'+buttons+'</details>':'')+'</div>')
}
$('subtitle').addEventListener('click',e=>{
 const id=e.target.closest('[data-related]')?.dataset.related
 const r=id&&rows.find(x=>x.id===id)
 if(r){reset();openRun(r)}
})
function render(){
 const steps=current(),j=run.job
 $('heading').textContent=headingText(run.title);showOrigin(active)
 $('subtitle').innerHTML=(headingText(run.title)!==friendly(run.title)?'<details><summary>Full direction</summary>'+esc(run.title)+'</details>':'')+
   '<div class="byline">'+pill(j?.dependency_status==='blocked'?'blocked':j?.state||active.status)+'<span>'+esc(run.profile)+'</span><span>'+date(j?new Date(j.updated*1000).toISOString():active.last)+'</span>'+(j?'<span>'+esc(j.request.request_id)+'</span>':'')+'</div>'
 relationships()
 const executed=steps.filter(s=>!['pending','running','queued','cancelling','failed','blocked','partial','cancelled'].includes(s.status)).length
 const all=steps.filter(s=>s.metrics&&Object.keys(s.metrics).length)
 const tests=all.reduce((n,s)=>n+Object.keys(s.metrics).length,0)
 const pieces=j?[['Verified stages',executed+' / '+steps.length],['Current stage',steps[latest()]?.title],['Metric values',tests],['Worker',j.host||'Unassigned']]:[[run.loops.length>1?'Events in loop':'Saved events',steps.length],['Loops',run.loops.length],[tests?'Metric values':'Evidence groups',tests||steps.reduce((n,s)=>n+artifacts(s).length,0)],['Latest event',cut(steps[latest()]?.title||'—',32)]]
 $('overview').innerHTML='<div class="stats">'+pieces.map(([k,v])=>'<div><small>'+k+'</small><strong>'+esc(v)+'</strong></div>').join('')+'</div>'+trends()
 $('toolbar').hidden=false;$('loopLabel').hidden=run.loops.length<2
 $('loops').replaceChildren(...run.loops.map((l,i)=>new Option((i+1)+' · '+cut(l.title,65),i)))
 $('loops').selectedIndex=loop
 $('askButton').hidden=active.kind!=='Archive'
 $('recordButton').hidden=!linked()
 $('recordButton').textContent=active.record?'Record tools':'Inspect record'
 if(active.record)$('subtitle').insertAdjacentHTML('beforeend',note('Sections follow the saved record. Individual stage times and intermediate snapshots are unavailable.'))
 q('.journey').hidden=false
 $('stepCount').textContent=steps.length
 stepView()
}
function go(i,v='evidence'){
 index=i;view=v;follow=false;stepView()
 if(innerWidth<850)$('focus').scrollIntoView({block:'start'})
}
// Group saved events by scientific purpose. Never infer execution from a recommendation.
const phases={
 research:'Research', ideas:'Ideation', design:'Design', build:'Implementation',
 validate:'Validation', experiment:'Experiments', evaluate:'Evaluation',
 director:'Scientific director', other:'Other evidence'
}
const entries={research:'research',ideate:'ideas',redesign:'design',code:'build',
 tune:'experiment',validate:'experiment',advance:'experiment',diagnose:'experiment'}
function phaseOf(s,job){
 if(Object.hasOwn(phases,s.presentation?.phase))return s.presentation.phase
 const key=String(s.stage).toLowerCase().replace(/[ -]+/g,'_')
 if(job){
   if(/^(collect_)?smoke/.test(key))return 'validate'
   if(key==='publish')return 'evaluate'
   return 'experiment'
 }
 if(/^(research|paper|literature)/.test(key))return 'research'
 if(/^(idea|refine)/.test(key))return 'ideas'
 if(/^(protocol|proposal|propose_experiment|experiment_design)/.test(key))return 'design'
 if(/^(implement|plan_implementation|code|create_model)/.test(key))return 'build'
 if(/^validat/.test(key))return 'validate'
 if(/^(director|scientific_director)/.test(key))return 'director'
 if(/^(evaluat|store_results|rank_next|propose_next|next_step|experiment_result|assessment|report)/.test(key))return 'evaluate'
 if(/^(reference|\d+$|seed|prepare_experiment|execute_experiment|submit_experiment|check_experiment|create_dataset|run_experiment|experiment_job|job)/.test(key))return 'experiment'
 return 'other'
}
function workflow(run){
 const groups=new Map(),edges=new Map(),choices=[]
 let prev
 for(const [l,part] of run.loops.entries())for(const [i,s] of part.steps.entries()){
   const p=phaseOf(s,run.job),event={l,i,p,s}
   if(!groups.has(p))groups.set(p,[])
   groups.get(p).push(event)
   const family=s.state?.root_run_family_id||s.state?.campaign_id
   const trace=s.source==='Stage snapshot'&&family
   const action=p==='director'?(s.output?.director_decision||s.output?.decision||s.state?.director_decision)?.action:null
   if(typeof action==='string')choices.push({...event,action,to:Object.hasOwn(entries,action)?entries[action]:null})
   if(trace&&prev?.trace===trace&&!['failed','blocked'].includes(prev.s.status)&&s.status!=='blocked'&&prev.action!=='stop'){
     const retry=s.stage===prev.s.stage
     if(prev.p!==p||retry){
       const key=prev.p+'>'+p
       const edge=edges.get(key)||{from:prev.p,to:p,count:0}
       edge.count++
       edges.set(key,edge)
     }
   }
   prev={...event,trace,action}
 }
 for(const {to} of choices){
   if(to&&!edges.has('director>'+to))edges.set('director>'+to,{from:'director',to,proposed:true})
 }
 const order=Object.keys(phases).filter(p=>groups.has(p)||p!=='other')
 return {groups,edges:[...edges.values()],choices,order}
}
function visit(l,i){
 loop=l;index=i;view='evidence';follow=false;render()
 }
function drawPipeline(){
 const panel=$('pipeline'),map=$('routeMap')
 panel.hidden=!!active.record
 if(panel.hidden)return
 const {groups,edges,choices,order}=workflow(run),selectedPhase=phaseOf(selected(),run.job)
 panel.querySelector('summary').textContent='Researcher workflow'
 $('provenance').textContent=(edges.some(e=>!e.proposed)?'Solid arrows connect consecutive snapshots.':'No verified transitions. ')+
   (edges.some(e=>e.proposed)?' Dashed arrows show recommendations only.':'')+' Missing evidence does not imply a skipped stage.'
 map.innerHTML=order.map(p=>{
   const rows=groups.get(p)||[],dest=rows.find(x=>x.l===loop)||rows.at(-1)
   const count=rows.length,done=rows.filter(x=>x.s.status==='succeeded').length
   const issue=rows.some(x=>x.s.status==='failed')?' · failed':rows.some(x=>x.s.status==='blocked')?' · blocked':''
   const meta=!count?'No evidence':run.job?done+' / '+count+' succeeded':count+(count===1?' event':' events')
   return '<button data-phase="'+p+'" aria-current="'+(p===selectedPhase)+'" '+(dest?'data-loop="'+dest.l+'" data-step="'+dest.i+'"':'disabled')+'>'+phases[p]+'<small>'+meta+issue+'</small></button>'
 }).join('')
 $('decisions').innerHTML=choices.map(({l,i,action,to})=>{
   const destination=to?' → '+phases[to]+(action==='validate'||action==='tune'?' (prepare)':''):''
   return '<button data-loop="'+l+'" data-step="'+i+'">'+(run.loops.length>1?'Loop '+(l+1)+' · ':'')+'Director decision · '+esc(label(action))+destination+'</button>'
 }).join('')
 $('decisions').hidden=!choices.length
 if(choices.length)$('decisions').insertAdjacentHTML('beforeend','<small>Decisions show intent. Select one to see the rationale.</small>')
 drawEdges(edges)
 centerStage()
 return groups.get(selectedPhase)
}
function drawEdges(edges){
 const map=$('routeMap')
 map.querySelector('svg')?.remove()
 map.style.paddingBlock='10px'
 if(!map.clientWidth||!edges.length)return
 const nodes=Object.fromEntries([...map.querySelectorAll('button')].map(b=>[b.dataset.phase,b]))
 const backCount=edges.filter(e=>nodes[e.from].offsetLeft>=nodes[e.to].offsetLeft).length
 const skipCount=edges.filter(e=>nodes[e.from].offsetLeft<nodes[e.to].offsetLeft&&nodes[e.from].nextElementSibling!==nodes[e.to]).length
 map.style.paddingBlock=(skipCount?24+skipCount*14:10)+'px '+(backCount?24+backCount*14:10)+'px'
 let returns=0,skips=0
 const ports=new Map()
 function port(node,back,side){
   const key=node.dataset.phase+back+side,n=ports.get(key)||0
   ports.set(key,n+1)
   return node.offsetLeft+node.offsetWidth*(.5+side*(.42-.33/(n+1)))
 }
 const paths=edges.map(({from,to,count,proposed})=>{
   const a=nodes[from],b=nodes[to],back=b.offsetLeft<=a.offsetLeft
   const adjacent=a.nextElementSibling===b
   const y=a.offsetTop,h=a.offsetHeight
   const x=port(a,back,1),end=port(b,back,-1)
   const lift=24+14*(back?returns++:adjacent?0:skips++)
   const d=adjacent?'M'+(a.offsetLeft+a.offsetWidth)+' '+(y+h/2)+' H'+(b.offsetLeft-4):
    back?'M'+x+' '+(y+h)+' v'+lift+' H'+end+' V'+(y+h+4):
    'M'+x+' '+y+' v-'+lift+' H'+end+' V'+(y-4)
   return '<path '+(proposed?'stroke-dasharray="5 4" ':'')+'d="'+d+'" marker-end="url(#arrow)"><title>'+phases[from]+' → '+phases[to]+(proposed?' · recommended':' × '+count)+'</title></path>'
 })
 map.insertAdjacentHTML('afterbegin','<svg aria-hidden="true" width="'+map.scrollWidth+'" height="'+map.clientHeight+'"><defs><marker id="arrow" viewBox="0 0 8 8" refX="6" refY="4" markerWidth="5" markerHeight="5" orient="auto"><polygon fill="#116b61" points="0,0 8,4 0,8"/></marker></defs>'+paths.join('')+'</svg>')
}
function centerStage(){
 const map=$('routeMap'),b=map.querySelector('[aria-current=true]')
 if(b)map.scrollLeft=b.offsetLeft+(b.offsetWidth-map.clientWidth)/2
 mapControls()
}
$('pipeline').ontoggle=()=>{if($('pipeline').open&&!$('pipeline').hidden&&selected())drawPipeline()}
function mapControls(){
 const map=$('routeMap'),end=map.scrollWidth-map.clientWidth
 $('mapNav').hidden=end<2
 $('mapLeft').disabled=map.scrollLeft<=1
 $('mapRight').disabled=map.scrollLeft>=end-1
}
$('routeMap').onscroll=mapControls
new ResizeObserver(mapControls).observe($('routeMap'))
for(const [id,dir] of [['mapLeft',-1],['mapRight',1]]){
 $(id).onclick=()=>{const map=$('routeMap');map.scrollLeft+=dir*map.clientWidth*.8}
}
for(const id of ['routeMap','decisions','flow'])$(id).onclick=e=>{
 const b=e.target.closest('button[data-step]')
 if(!b)return
 visit(+b.dataset.loop,+b.dataset.step)
 if(innerWidth<850)q(id==='routeMap'?'.path':'#focus').scrollIntoView({block:'start'})
 if(!e.detail)q(id==='flow'?'.node[aria-current=true]':'#routeMap [aria-current=true]')?.focus({preventScroll:true})
}
function stepView(){
 const s=selected()
 if(!s){
   index=0
   route()
   $('pipeline').hidden=q('.journey').hidden=true
   $('subtitle').insertAdjacentHTML('beforeend',note('No events saved for this loop yet. Refresh to check again.'))
   return
 }
 route();drawTrend()
 if(active.trials?.length){
   for(const b of $('list').querySelectorAll('.run[data-id]')){
     const r=tree.byId.get(b.dataset.id)
     if(r?.kind==='Trial')b.setAttribute('aria-current',r.parent===active.id&&r.loop===loop&&r.step===index)
   }
 }
 const flat=active.record||active.coverage==='journal'||['Study','Plan'].includes(active.kind)
 $('pipeline').hidden=!!flat
 const scroll=$('flow').scrollTop,rows=flat?current().map((s,i)=>({l:loop,i,s})):drawPipeline()
 const pos=rows.findIndex(x=>x.i===index&&x.l===loop)
 $('phaseTitle').textContent=active.record?'Record sections':active.coverage==='journal'?'Campaign steps':flat?(active.kind==='Study'?'Study events':'Plan sections'):phases[phaseOf(s,run.job)]
 $('stepCount').textContent=rows.length
 $('flow').innerHTML=rows.map(({s:a,i,l},n)=>{
   const st=a.status||(a.groups?.Errors?.length?'failed':'recorded')
   const prefix=run.loops.length>1?'Loop '+(l+1)+' · ':''
   return '<button class="node '+tone(st)+'" aria-current="'+(n===pos)+'" data-index="'+i+'" data-step="'+i+'" data-loop="'+l+'"><span class="dot">'+(st==='succeeded'?'✓':st==='failed'?'!':n+1)+'</span><span><strong>'+esc(cut(a.title||label(a.stage),59))+'</strong><small>'+prefix+esc(label(st))+(a.date?' · '+date(a.date,true):'')+'</small></span></button>'
 }).join('')
 $('flow').scrollTop=scroll
 const node=q('.node[aria-current=true]')
 if(node){const rect=node.getBoundingClientRect(),box=$('flow').getBoundingClientRect();if(rect.bottom>box.bottom||rect.top<box.top)$('flow').scrollTop+=rect.top-box.top-24}
 const trial=tree.groups.get(active.id)?.some(r=>r.kind==='Trial'&&r.loop===loop&&r.step===index)
 $('stepHeader').innerHTML='<div class="line"><span class="eyebrow">Event '+(pos+1)+' of '+rows.length+'</span><span><button id="prev" aria-label="Previous event" '+(pos?'':'disabled')+'>←</button> <button id="next" aria-label="Next event" '+(pos+1<rows.length?'':'disabled')+'>→</button></span></div><h2>'+(trial?objectIcon('Trial'):'')+esc(cut(s.title,150))+'</h2><div class="byline">'+pill(s.status||(s.groups?.Errors?.length?'failed':'recorded'))+'<span>'+esc(s.source)+'</span>'+(s.date?'<span>'+date(s.date)+'</span>':'')+'</div>'
 for(const [id,offset,other] of [['prev',-1,'next'],['next',1,'prev']]){
   $(id).onclick=e=>{
     visit(rows[pos+offset].l,rows[pos+offset].i)
     // visit() rebuilds the header. Keep keyboard focus on the replacement
     // navigation control, or the remaining enabled control at an endpoint.
     if(!e.detail)($(id).disabled?$(other):$(id)).focus({preventScroll:true})
   }
 }
 $('tabs').querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.view===view))
 q('[data-view=files]').textContent='Artifacts ('+artifacts(s).length+')'
 detail(s)
}

function friendly(title){return String(title||'')}
function meta(s,k){return s.presentation?.columns?.[k]||{}}
function condition(k){return current().map(s=>meta(s,k).label||Object.values(s.presentation?.columns||{}).find(c=>c.series===k)?.label).find(Boolean)||String(k)}
function series(s,k){
 return meta(s,k).series||(s.total&&!s.presentation?k.replace(/^(\w+)\.\d+-/,'$1.'):k)
}
function format(s,v){return s.total?percent(v,s.total):s.presentation?.format==='ratio'?percent(v,1):String(v)+(s.presentation?.unit||'')}
function trends(){
 const trials=current().map((s,i)=>({...s,i})).filter(s=>Object.keys(s.metrics||{}).length&&(s.presentation?.trend??!['reference','collect-smoke'].includes(s.stage)))
 if(trials.length<2)return ''
 const keys=Object.keys(trials[0].metrics).map(k=>series(trials[0],k))
 const points=trials.map(s=>Object.fromEntries(Object.entries(s.metrics).map(([k,v])=>[series(s,k),v])))
 const common=[...new Set(keys)].filter(k=>points.every(p=>k in p))
 if(!common.length)return ''
 const key=common[0]
 return '<section class="trend"><div class="line"><h3>Across trials</h3><label><span class="sr">Choose condition</span><select id="series">'+common.map(k=>'<option value="'+esc(k)+'">'+esc(condition(k))+'</option>').join('')+'</select></label></div><div id="points"></div><small>Each point opens its trial.</small></section>'
}
function drawTrend(){
 if(!$('series'))return
 const key=$('series').value
 const items=current().map((s,i)=>({...s,i})).filter(s=>Object.keys(s.metrics||{}).length&&(s.presentation?.trend??!['reference','collect-smoke'].includes(s.stage)))
 $('points').innerHTML=items.map(s=>{
  const match=Object.keys(s.metrics).find(k=>series(s,k)===key)
  const score=esc(format(s,s.metrics[match]))
  const width=s.total?percent(s.metrics[match],s.total):s.presentation?.format==='ratio'?percent(s.metrics[match],1):'0%'
  return '<button data-jump="'+s.i+'" aria-current="'+(s.i===index)+'"><small>'+esc(s.title.replace('Verify ',''))+'</small><b>'+score+'</b><span class="meter"><i style="width:'+width+'"></i></span></button>'
 }).join('')
 $('series').onchange=drawTrend
 $('points').onclick=e=>{
   const b=e.target.closest('[data-jump]')
   if(!b)return
   const point=b.dataset.jump
   go(+point)
   if(!e.detail)$('points').querySelector('[data-jump="'+CSS.escape(point)+'"]')?.focus({preventScroll:true})
 }
}
function progress(s){
 const lines=s.output?.progress_log||[]
 if(!lines.length||s.status!=='running')return ''
 const scores=lines.map(line=>line.match(/^(\S+) (\d+) \/ (\d+)$/)).filter(Boolean).slice(-4)
 if(scores.length)return '<div class="guide"><b>Latest worker scores</b><small> · awaiting verification</small>'+scores.map(([,name,n,total])=>'<div class="line"><span>'+esc(condition(name.replace(/^\d+-/,'')))+'</span><b>'+percent(+n,+total)+'</b></div>').join('')+'</div>'
 return '<div class="guide"><b>Latest worker update</b><p>'+esc(lines.at(-1))+'</p><small>Live output · awaiting verification</small></div>'
}
function stateTree(v){
 if(!v||typeof v!=='object')return raw(v)
 return Object.entries(v).map(([k,value])=>{
 const name=label(k),short=typeof value==='string'&&value.length<130||typeof value==='number'||typeof value==='boolean'
 return short?'<div class="field"><small>'+esc(name)+'</small><p>'+esc(value)+'</p></div>':section(name+(Array.isArray(value)?' ('+value.length+')':''),raw(value))
 }).join('')
}
const guides=[
 [/progress log/i,'Recent progress printed by the worker. These values are provisional until the verification stage.'],
 [/snapshot/i,'Identifier for the exact set of results sent to storage.'],
 [/director|decision|next step|suggestion/i,'The researcher’s recommendation and rationale. A proposed follow-up does not mean another trial started.'],
 [/paper|research artifact|literature|source/i,'Sources or study notes used to form hypotheses. These describe prior work, not measurements from this run.'],
 [/protocol|configuration|design/i,'Defines the model, training settings, test set and controls. Use this to check whether two scores are comparable.'],
 [/implementation plan/i,'Proposed code changes and tests before execution.'],
 [/idea|proposal|hypothesis/i,'A candidate explanation or experiment. Compare it with the later evaluation to see whether it held up.'],
 [/code|implementation/i,'The implementation saved with this stage, which may differ from the current checkout.'],
 [/prompt template/i,'The current profile instructions. The historical prompt may have been different.'],
 [/prompt/i,'Instructions recorded for the model at this step.'],
 [/error|logs/i,'Diagnostic messages captured during execution. Look for the first failure before later retries.'],
 [/metrics|result|evaluation|report|assessment/i,'Measured outcomes or the researcher’s interpretation of them. Compare with earlier stages and controls.'],
 [/state|event/i,'Recorded state or transitions at this stage. Missing fields were not captured.'],
 [/artifact/i,'A saved output or reference to a file used by this stage. Open it to inspect its recorded contents or location.']
]
function explain(k){return guides.find(([r])=>r.test(k))?.[1]||'Supporting information saved with this step. Open the entry to inspect the original fields.'}
function describe(name){return current().map(s=>meta(s,name).description).find(Boolean)||'Saved evidence'}
function artifacts(s){
 let entries=Object.entries(s.groups||{}).map(([name,value])=>({name,value,description:explain(name)}))
 for(const [k,v] of Object.entries(s.output||{}))if(k!=='total')entries.push({name:label(k),value:v,description:k==='mlflow_run_id'?'The tracking identifier for the published run.':explain(k)})
 if(s.state?.events?.length)entries.push({name:'Execution events',description:explain('events'),value:s.state.events})
 return entries.concat((s.files||[]).map(f=>({...f,description:f.description||describe(f.name)})))
}
function previous(){
 if(index)return current()[index-1]
 return loop?run.loops[loop-1].steps.at(-1):null
}
function snapshot(s){
 return s?.state&&Object.keys(s.state).length?s.state:s?.groups||{}
}
const note=text=>'<p class="note">'+esc(text)+'</p>'
function section(name,body,open=false,id=''){
 return '<details '+(open?'open':'')+' id="'+id+'"><summary>'+esc(name)+'</summary>'+body+'</details>'
}
function values(items){
 if(Array.isArray(items)&&items.every(x=>x?.label!==undefined&&x.text!==undefined))
 return items.map(x=>'<div class="field"><small>'+esc(x.label)+'</small><p>'+esc(x.text)+'</p></div>').join('')
 return raw(items)
}
function table(s){
 const scores=Object.entries(s.metrics||{})
 if(!scores.length)return ''
 const prior=current().slice(0,index).reverse().find(x=>x.total===s.total&&Object.keys(x.metrics||{}).length&&x.presentation?.trend!==false)
 const old=new Map(Object.entries(prior?.metrics||{}).map(([k,v])=>[series(prior,k),v]))
 const lines=scores.map(([k,v])=>{
   const prev=old.get(series(s,k)),delta=prev==null?'—':((v-prev)*(s.total?100/s.total:s.presentation?.format==='ratio'?100:1)).toFixed(3)
   const name=esc(meta(s,k).label||k)
   const file=meta(s,k).file||k
   const link=s.files?.some(f=>f.name===file)?'<button class="link" title="'+esc(describe(k))+'" data-file="'+esc(file)+'">'+name+'</button>':name
   const denominator=s.total||(s.presentation?.format==='ratio'?1:0)
   const bar=denominator?'<div class="bar"><i style="width:'+Math.max(0,Math.min(100,v*100/denominator))+'%"></i></div>':''
   return '<tr><td>'+link+'</td><td>'+bar+'</td><td>'+esc(format(s,v))+'</td><td>'+esc(v)+(s.total?'/'+esc(s.total):'')+'</td><td>'+delta+'</td></tr>'
 })
 return '<h3>'+esc(s.presentation?.title||'Metrics')+'</h3>'+note(s.presentation?.guide||'Select a linked metric for evidence.')+
 '<input id="condition" type="search" placeholder="Filter metrics"><div class="table"><table><thead><tr><th>Measure</th><th></th><th>Value</th><th>Raw</th><th>Change</th></tr></thead><tbody>'+lines.join('')+'</tbody></table></div>'
}
function detail(s){
 const out=$('detail'),prev=previous(),files=artifacts(s),state=snapshot(s)
 let html=''
 if(view==='state'){
   html=note(s.source==='Stage snapshot'?'Saved after this stage. Sensitive fields are excluded.':s.source==='Execution event log'?'Reconstructed from the queue and recorded transitions. This is not a complete model checkpoint.':'Only the fields captured in this source are available.')
   if(run.job)html+=section('Current job settings',raw(run.job.request))
   html+=Object.keys(state).length?'<button id="export">Download state</button>'+stateTree(state):note('No state snapshot was saved for this stage.')
 }else if(view==='changes'){
   if(!prev)html=note('This is the first saved step. Later steps compare against it.')
   else {
     const before=snapshot(prev)
     html=note('Compared with '+prev.title+'. Fields absent from a record may simply have been omitted.')
     const fields=[...new Set([...Object.keys(before),...Object.keys(state)])].filter(k=>json(before[k])!==json(state[k]))
     html+=table(s)
     html+=fields.length?fields.map(k=>section((!(k in before)?'Added · ':!(k in state)?'Not captured · ':'Changed · ')+label(k),
       '<h4>Before</h4>'+raw(before[k]??'Not recorded')+'<h4>After</h4>'+raw(state[k]??'Not recorded'))).join(''):note('No differences in comparable saved state fields.')
   }
 }else if(view==='files'){
   html=files.length?note('Saved at '+s.title+'. Select an artifact for its contents.')+'<label class="sr" for="artifactFilter">Find artifacts</label><input type="search" id="artifactFilter" placeholder="Find an artifact">'+files.map((f,i)=>'<button class="artifactRow" data-art="'+i+'"><b>'+esc(f.name)+' ↗</b><span>'+esc(f.description)+'</span></button>').join(''):note('No artifacts were attached to this stage.')
 }else{
   const summary=s.summary||(Object.keys(s.metrics||{}).length?'Recorded metrics':files.length?'Saved evidence':'No outcome was saved.')
   html='<p class="summary">'+esc(s.status==='failed'?String(summary).slice(-520):cut(summary,520))+'</p>'+(String(summary).length>520?section('Full summary',raw(summary)):'')
   if(s.status==='pending')html+=note('No output yet.')
   if(s.output?.decision||s.output?.director_decision||s.state?.director_decision){
     const d=s.output?.decision||s.output?.director_decision||s.state.director_decision
     html+='<div class="guide"><b>Director · '+esc(label(d.action))+'</b><p>'+esc([d.reason!==summary?d.reason:'',d.direction].filter(Boolean).join('\n\n'))+'</p></div>'
   }
   html+=progress(s)
   if(s.state?.events)html+=s.state.events.map(e=>'<div class="event">'+pill(e.state)+'<span>'+esc(e.message)+'</span><small>'+date(e.at)+'</small></div>').join('')
   html+=table(s)
   if(s.presentation?.settings)html+=section(s.presentation.settings,raw(state))
   const evidence=files.filter(f=>!f.file&&f.name!=='Execution events')
   if(evidence.length)html+='<h3>Saved evidence</h3>'+evidence.map((f,i)=>section(f.name,note(f.description)+values(f.value),false,'step'+i)).join('')
   if(!evidence.length&&!s.total&&!s.state?.events?.length&&Object.keys(state).length)html+=section('Recorded fields',raw(state))
 }
 out.innerHTML=html
 if($('export'))$('export').onclick=()=>download(state,'step-'+(index+1)+'.json')
 for(const [id,query] of [['condition','tbody tr'],['artifactFilter','.artifactRow']])if($(id))$(id).oninput=()=>out.querySelectorAll(query).forEach(el=>el.hidden=!el.textContent.toLowerCase().includes($(id).value.toLowerCase()))
 out.onclick=e=>{
   const a=e.target.closest('[data-art],[data-file]')
   if(a)preview(a.dataset.art!=null?files[+a.dataset.art]:files.find(f=>f.name===a.dataset.file))
 }
}
function download(value,title){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([json(value)],{type:'application/json'}));a.download=title;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)
}
let previewSerial=0
async function preview(f){
 if(!f)return
 const version=++previewSerial
 $('fileTitle').textContent=f.name
 $('preview').showModal()
 const box=$('fileBody')
 box.innerHTML=note(f.description)+'<div id="payload">Loading…</div>'
 try{
   const prediction=!f.handle&&f.file&&f.size&&f.value===undefined
   const path=f.handle?['artifacts',f.handle]:prediction?['predictions',f.phase||'main',f.size,f.file]:null
   const value=path?await get('/workspace/runs/'+[active.id,...path].map(encodeURIComponent).join('/')):f.value
   const isPrediction=prediction||f.kind==='predictions'
   if(version!==previewSerial)return
   $('payload').innerHTML='<button id="saveFile">Download JSON</button>'+(isPrediction?'<label><input type="checkbox" id="errorsOnly"> Incorrect only</label><div id="answers"></div>':values(value))
   $('saveFile').onclick=()=>download(value,f.file||'artifact.json')
   if(isPrediction){
     const draw=()=>{$('answers').innerHTML=value.filter(x=>!$('errorsOnly').checked||!x.correct).map(x=>'<article class="question"><b>'+esc(x.id)+' · '+(x.correct?'Correct':'Incorrect')+'</b><p>'+esc(x.question??'Question not recorded')+'</p>Expected <b>'+esc(x.expected??'Not recorded')+'</b> · Generated <code>'+esc(x.generated??x.text??'Not recorded')+'</code></article>').join('')||note('No incorrect answers.')}
     $('errorsOnly').onchange=draw;draw()
   }
 }catch{if(version===previewSerial)$('payload').textContent='Artifact missing or unavailable on this host.'}
}

function reset(){
 for(const el of q('.filters').querySelectorAll('input,select')){if(el.type==='checkbox')el.checked=false;else el.value=''}
 cap=80;list();if(!active&&rows.length)openRun(rows[0],false)
}
$('clear').onclick=reset
q('.filters').oninput=e=>{
 cap=80
 if(e.target.id==='profiles'){
   $('minMetric').value=$('maxMetric').value=''
   const hits=list()
   if(e.target.value&&active?.profile!==e.target.value){
     if(hits.length)openRun(hits[0],false)
     else {
       serial++;active=run=null;target=new URLSearchParams()
       history.replaceState(null,'',location.pathname+location.search)
       $('inspector').hidden=$('toolbar').hidden=$('pipeline').hidden=$('ask').hidden=q('.journey').hidden=$('copy').hidden=true
       $('origin').textContent=e.target.value;$('heading').textContent='No matching runs'
       for(const id of ['subtitle','overview','detail','flow','answer'])$(id).replaceChildren()
     }
   }
 }else{const hits=list();if(!active&&hits.length)openRun(hits[0],false)}
}
$('list').onclick=e=>{
 const b=e.target.closest('button')
 if(!b)return
 if(b.id==='reset')return reset()
 if(b.id==='more'){cap+=80;return list()}
 openRun(rows.find(r=>r.id===b.dataset.id))
}
$('loops').onchange=()=>{loop=+ $('loops').value;index=0;view='evidence';follow=false;render()}
$('tabs').onclick=e=>{if(e.target.dataset.view){view=e.target.dataset.view;follow=false;stepView()}}
$('copy').onclick=async()=>{try{await navigator.clipboard.writeText(location.href);$('copy').textContent='Copied'}catch{$('copy').textContent='Copy address bar'}setTimeout(()=>$('copy').textContent='Copy link',1700)}
$('recordButton').onclick=()=>{
 if(active.record){
   $('inspector').hidden=!$('inspector').hidden
   q('.journey').hidden=!$('inspector').hidden
   $('recordButton').textContent=$('inspector').hidden?'Record tools':'Back to progression'
 }else{
   const r=linked()
   if(r)openRun(sources.record.find(x=>x.record===r))
 }
}
$('refresh').onclick=()=>{
 if(active){
   target=new URLSearchParams({run:active.id,loop,step:index,view})
   openRun(active,false,true)
 }
 load(true)
}
$('browse').onclick=()=>{
 document.body.classList.add('browsing')
 $('filter').focus()
}
$('backToRun').onclick=()=>{
 document.body.classList.remove('browsing')
 $('browse').focus()
}
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&document.body.classList.contains('browsing')&&!q('dialog[open]'))$('backToRun').click()
})
$('tools').onclick=async()=>{
 $('system').showModal()
 try{
  const data=await get('/workspace/devices')
  $('devices').innerHTML='<h3>Workers</h3>'+data.map(w=>'<div class="event"><b>'+esc(cut(w.name,23))+'</b>'+pill(w.online?'online':'offline')+'<span>'+esc(w.stage||'No managed stage')+'</span></div>').join('')
 }catch{$('devices').textContent='Worker inventory unavailable'}
}
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>b.closest('dialog').close())
$('askButton').onclick=()=>{$('ask').hidden=!$('ask').hidden;if(!$('ask').hidden)$('question').focus()}
q('#ask form').onsubmit=async e=>{
 e.preventDefault()
 const n=serial
 $('answer').textContent='Reading saved steps…'
 try{
  const reply=await get('/runs/'+encodeURIComponent(active.id)+'/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:$('question').value})})
  if(n!==serial)return
  $('answer').innerHTML='<p>'+esc(reply.answer)+'</p>'
  for(const ref of reply.sources){
    const b=document.createElement('button');b.textContent=ref.title;b.onclick=()=>{loop=ref.loop;index=ref.step;view='evidence';render()};$('answer').append(b)
  }
 }catch{if(n===serial)$('answer').textContent='Unable to answer. The saved evidence is still available.'}
}
let polling=false
setInterval(async()=>{
 if(document.hidden||polling||loading)return
 polling=true
 try{
  const rev=revision,res=await get('/workspace/runs?live=true')
  if(rev!==revision)return
  const ids=new Set(res.runs.map(r=>r.id))
  sources.workspace=[...res.runs,...(sources.workspace||[]).filter(r=>!ids.has(r.id)&&(r.kind!=='Execution'||res.alerts?.length))]
  const r=res.runs.find(r=>r.id===active?.id)
  if(r&&run&&(active.last!==r.last||follow&&r.status==='running')){
    const n=serial,data=await get('/workspace/runs/'+r.id)
    if(n===serial&&json(data)!==json(run)){active=r;run=data;if(follow)index=latest();const saved=$('series')?.value;render();if(saved&&$('series')){$('series').value=saved;drawTrend()}}
  }
  merge()
 }catch{$('sync').textContent='Live update paused'}
 finally{polling=false}
},15000)
load()
