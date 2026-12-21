// A route always keeps its own evidence, even when several users share one caller.
function relationshipRoutes(log, accounts, filter={}){
 const risks=new Map(accounts.map(a=>[a.actor,new Map(a.days.filter(d=>d.flagged).map(d=>[d.day,d]))]))
 const grouped=new Map()
 const q=(filter.search||'').trim().toLowerCase()
 for(const e of log){
  const alert=risks.get(e.actor)?.get(e.day)
  if(filter.flagged&&!alert || filter.date&&filter.date!==e.day ||
     filter.actor&&filter.actor!==e.actor || filter.caller&&filter.caller!==e.via ||
     filter.collection&&filter.collection!==e.c)continue
  if(q&&![e.actor,e.via,e.c,e.op].some(v=>v.toLowerCase().includes(q)))continue
  const type=e.via_type||(e.group==='service'?'service':'principal')
  const key=JSON.stringify([e.actor,e.via,type,e.op,e.c,alert?e.day:null])
  if(!grouped.has(key))grouped.set(key,{
   actor:e.actor,delegated:e.group==='user',via:e.via,type,op:e.op,c:e.c,
   alert,rows:[],returned:null,unknown:0,days:new Set()
  })
  const route=grouped.get(key)
  route.rows.push(e)
  route.days.add(e.day)
  if(e.n==null)route.unknown++
  else route.returned=(route.returned??0)+e.n
 }
 return [...grouped.values()].sort((a,b)=>Number(!!b.alert)-Number(!!a.alert)||
  (b.alert?.score??0)-(a.alert?.score??0)||b.rows.length-a.rows.length)
}

function relationshipPanel(){
 if(!events.length)return card('<p class="empty">Add an application query log to map users, callers and collections. Stored vectors alone cannot identify access paths.</p>')
 return `<div class="tools" id="routeTools">
  <input type="search" id="routeSearch" placeholder="Search actor, caller, operation or collection" aria-label="Search relationships">
  <select id="routeScope" aria-label="Activity scope"><option value="all">All activity</option><option value="alerts">Flagged days only</option></select>
  <input type="date" id="routeDate" aria-label="Activity date">
  <button id="routeClear">Reset</button></div>
  <div id="routeFilters"></div>
  <section class="card mapCard">
   <div class="bar"><h2>Access paths</h2><div class="chartKey"><span><i class="dot alertDot"></i>Flagged actor-day</span><span><i class="dot"></i>Other activity</span></div></div>
   <div class="mapNote" id="routeCount"></div>
   <div class="scroll" id="network"></div>
   <div class="bar mapFoot"><small>Select a user, caller or collection to filter. Select an operation to inspect requests.</small><div id="routePages"></div></div>
  </section>
  <div id="pathEvidence"></div>`
}

function setupRelationships(actor,date){
 if(!$('routeTools'))return
 let filters={actor,date},routes=[],start=0,selected=0
 const size=6
 const network=$('network')
 if(!actor&&actors.some(a=>a.days.some(d=>d.flagged)))$('routeScope').value='alerts'
 $('routeDate').value=date
 function render(){
  filters.search=$('routeSearch').value
  filters.flagged=$('routeScope').value==='alerts'
  filters.date=$('routeDate').value
  routes=relationshipRoutes(events,actors,filters)
  start=0
  selected=0
  $('routeFilters').innerHTML=['actor','caller','collection'].filter(k=>filters[k]).map(k=>
    `<button data-remove="${k}">${title(k)} · ${esc(filters[k])} ${icon('x')}</button>`).join('')
  draw()
 }
 $('routeFilters').onclick=e=>{
  const chip=e.target.closest('[data-remove]')
  if(chip){delete filters[chip.dataset.remove];render()}
 }
 $('routeSearch').oninput=render
 $('routeDate').onchange=render
 $('routeScope').onchange=render
 $('routeClear').onclick=()=>{
  filters={}
  $('routeDate').value=$('routeSearch').value=''
  $('routeScope').value='all'
  render()
 }
 function draw(){
  const visible=routes.slice(start,start+size)
  const requests=routes.reduce((n,r)=>n+r.rows.length,0)
  $('routeCount').textContent=fmt(requests)+(requests===1?' request':' requests')+' across '+fmt(routes.length)+(routes.length===1?' path':' paths')+
   (routes.length>size?' · Showing '+(start+1)+'–'+(start+visible.length):'')+
   '. Flags apply to an account and day. Individual requests need review.'
  $('routePages').innerHTML=routes.length<=size?'':`<button id="earlier" ${start===0?'disabled':''}>Previous</button><button id="later" ${start+size>=routes.length?'disabled':''}>Next</button>`
  if($('earlier')){
   $('earlier').onclick=()=>{start-=size;selected=start;draw()}
   $('later').onclick=()=>{start+=size;selected=start;draw()}
  }
  if(!visible.length){
   network.innerHTML='<p class="empty">No matching requests. Change the date or reset the filters.</p>'
   $('pathEvidence').replaceChildren()
   return
  }
  const columns=[new Map(),new Map(),new Map(),new Map()]
  function add(col,value,idx,label,sub,kind){
   const nodes=columns[col]
   if(!nodes.has(value))nodes.set(value,{col,label,sub,kind,ids:[],value})
   const node=nodes.get(value)
   node.ids.push(idx)
   return node
  }
  const chains=visible.map((r,i)=>{
   const idx=start+i
   return [
    r.delegated?add(0,r.actor,idx,r.actor.slice(5),'End user','actor'):null,
    add(1,JSON.stringify([r.via,r.type]),idx,r.via,r.type==='service'?'Service account':'Logged principal','caller'),
    add(2,idx,idx,r.op+' × '+fmt(r.rows.length),r.alert?shortDate(r.alert.day)+' · Risk '+fmt(r.alert.score):r.days.size===1?shortDate([...r.days][0]):r.days.size+' days','activity'),
    add(3,r.c,idx,r.c,'Collection','collection')
   ].filter(Boolean)
  })
  const nodes=[]
  const height=Math.max(2,visible.length)*79
  columns.forEach((col,j)=>{
   let pos=0
   for(const n of col.values()){
    n.y=height*(++pos-.5)/col.size
    n.x=2+j*26
    nodes.push(n)
   }
  })
  const links=chains.map((path,i)=>path.slice(1).map((node,k)=>{
   const from=path[k],x=from.x+18
   return `<path data-edge="${start+i}" class="${visible[i].alert?'warn':''}" vector-effect="non-scaling-stroke" d="M${x} ${from.y} C${x+4} ${from.y},${node.x-4} ${node.y},${node.x} ${node.y}"/>`
  }).join('')).join('')
  const buttons=nodes.map((n,i)=>{
   const warn=n.ids.some(id=>routes[id].alert)
   const glyph=['Actors','shield','activity','Collections'][n.col]
   return `<button class="vertex ${n.kind} ${warn?'warn':''}" data-node="${i}" style="left:${n.x}%;top:${n.y}px" title="${esc(n.label)} · ${esc(n.sub)}">
    <i>${icon(glyph)}</i><span><b>${esc(n.label)}</b><small>${esc(n.sub)}</small></span></button>`
  }).join('')
  network.innerHTML=`<div class="mapCanvas">
   <div class="mapHead"><span>End user</span><span>Caller</span><span>Operation</span><span>Collection</span></div>
   <div class="mapBody" style="height:${height}px">
    <svg aria-hidden="true" width="100%" height="${height}" viewBox="0 0 100 ${height}" preserveAspectRatio="none">${links}</svg>
    ${columns[0].size?'':'<small class="direct">No delegated user in these rows</small>'}
    ${buttons}
   </div></div>`
  const vertices=[...network.querySelectorAll('[data-node]')]
  const edges=[...network.querySelectorAll('[data-edge]')]
  function highlight(ids){
   edges.forEach(el=>el.classList.toggle('lit',ids.includes(Number(el.dataset.edge))))
   vertices.forEach((el,i)=>el.classList.toggle('lit',nodes[i].ids.some(id=>ids.includes(id))))
  }
  function select(idx){
   selected=idx
   highlight([idx])
   vertices.forEach((el,i)=>{
    if(nodes[i].kind==='activity')el.setAttribute('aria-pressed',nodes[i].ids.includes(idx))
   })
   relationshipEvidence(routes[idx])
  }
  vertices.forEach((btn,i)=>{
   const node=nodes[i]
   btn.onmouseenter=btn.onfocus=()=>highlight(node.ids)
   btn.onmouseleave=btn.onblur=()=>highlight([selected])
   btn.onclick=()=>{
    if(node.kind==='activity'){
     select(node.value)
     $('pathEvidence').scrollIntoView({block:'nearest'})
    }
    else{
     filters[node.kind]=node.kind==='caller'?routes[node.ids[0]].via:node.value
     render()
    }
   }
  })
  select(selected)
 }
 render()
}

function relationshipEvidence(route){
 const a=actors.find(a=>a.actor===route.actor)
 const day=route.alert?.day
 const count=route.rows.length
 const parts=[route.actor,...(route.delegated?[route.via]:[]),route.op,route.c]
 const summary=`<div class="bar"><div class="routeTitle">${parts.map(p=>`<b>${esc(p)}</b>`).join(icon('right'))}</div>
  ${a?`<button class="primary" id="inspectActor">${day?'Why flagged?':'Review actor'}</button>`:''}</div>
  <div class="mapNote">${fmt(count)} requests · ${fmt(route.returned)} known returns${route.unknown?' · '+fmt(route.unknown)+' missing return counts':''}
   ${day?' · '+day+' · Risk '+fmt(route.alert.score)+' against threshold '+fmt(route.alert.threshold):' · No daily alert on these rows'}</div>`
 $('pathEvidence').innerHTML=card(summary+'<div id="pathRows"></div>')
 if($('inspectActor'))$('inspectActor').onclick=()=>reviewActor(a,day||[...route.days][0])
 function show(offset){
  const rows=route.rows.slice(offset,offset+12).map(e=>row([e.row,esc(e.timestamp),esc(e.actor),esc(e.via),esc(e.op),esc(e.c),fmt(e.n)]))
  $('pathRows').innerHTML=table('Log row|Timestamp|Actor|Caller|Operation|Collection|Returned',rows)+
    `<div class="bar"><small>${offset+1}–${offset+rows.length} of ${fmt(count)} requests</small>
    <div class="actions"><button id="prevRows" ${offset?'':'disabled'}>Previous rows</button><button id="nextRows" ${offset+12<count?'':'disabled'}>Next rows</button></div></div>`
  $('prevRows').onclick=()=>show(offset-12)
  $('nextRows').onclick=()=>show(offset+12)
 }
 show(0)
}

if(typeof module!=='undefined')module.exports={relationshipRoutes}
