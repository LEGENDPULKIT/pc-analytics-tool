const $=id=>document.getElementById(id)
const esc=x=>String(x??'—').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const fmt=n=>n==null?'—':n.toLocaleString('en-US')
const title=x=>esc(x.replaceAll('_',' ').replace(/^./,s=>s.toUpperCase()))
const paths={
 'Live monitor':'M8 8a6 6 0 0 0 0 8m8-8a6 6 0 0 1 0 8M5 5a10 10 0 0 0 0 14M19 5a10 10 0 0 1 0 14M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
 'Query analyzer':'M5 3l15 9-15 9z',
 Relationships:'M9 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M21 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0M9 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0M9 7l6 4m0 2-6 4',
 Overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 Findings:'M12 3 2 21h20z M12 10v4m0 3v.2',
 Collections:'M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5',
 Actors:'M15 21v-2a6 5 0 0 0-12 0v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M16 4q6 4 0 7m1 4q5 1 4 6',
 'Query log':'M3 6h1m4 0h13M3 12h1m4 0h13M3 18h1m4 0h13',
 Report:'M5 2h9l5 5v15H5z M14 2v6h5M9 12h6m-6 5h6',
 activity:'M2 12h5l3-9 5 18 3-9h4',down:'M12 3v12m-5-5 5 5 5-5 M3 16v5h18v-5',
 plus:'M12 4v16M4 12h16',right:'M9 5l7 7-7 7',menu:'M3 5h18M3 12h18M3 19h18',x:'M5 5l14 14M19 5 5 19',
 shield:'M12 2 3 6q0 12 9 16 9-4 9-16z M8 12l3 3 5-6',refresh:'M3 10a9 9 0 1 1 1 7M3 4v6h6'
}
const icon=name=>`<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${paths[name]}"/></svg>`
document.querySelectorAll('i[data-i]').forEach(i=>i.innerHTML=icon(i.dataset.i))
const levels=['high','medium','low'], colors=['#ed7667','#f2b74d','#809bd5']
const sources={external:'Gateway snapshot',queries:'Query session',sample:'Sample data',scan:'Read-only scan',load:'Pinecone upload',local:'Local files'}
const checks={activity_shift:'Unusual account activity',zero_vector:'Zero vector',duplicate_vector:'Duplicate vector',expired:'Expired record',public_email:'Public email address',no_reads:'No reads observed'}
const pages=['Overview','Live monitor','Query analyzer','Relationships','Findings','Collections','Actors','Query log','Report']
let data,s,events,findings,actors,page,urls=[]
const pill=l=>`<span class="pill ${l}">${title(l)}</span>`
const table=(columns,rows)=>rows.length?`<div class="scroll"><table><thead><tr>${columns.split('|').map(x=>'<th>'+x+'</th>').join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`:'<p class="empty">No matching entries in this audit.</p>'
const row=(values,attr='')=>`<tr ${attr}>${values.map(x=>'<td>'+x+'</td>').join('')}</tr>`
const card=body=>`<div class="card">${body}</div>`
const bar=(name,extra='')=>`<div class="bar"><h2>${name}</h2>${extra}</div>`
const subject=f=>f.entity_type==='record'?JSON.parse(f.entity_id).join(' / '):f.entity_id
function findingTable(list){
 return table('Severity|Finding|Subject|Area|Reference|',list.map(f=>row([pill(f.severity),`<button class="link">${checks[f.check]||title(f.check)}</button>`,esc(subject(f)),title(f.area),esc(f.finding_id),icon('right')],`data-f="${f.idx}"`)))
}
function go(name,filter='',day=''){
 if(queryBusy)return
 stopMonitor()
 if(page==='Query analyzer' && $('queryForm'))saveQueryForm()
 window.onresize=null
 if(name!=='Query log')investigation=null
 page=name
 $('rail').classList.remove('open')
 $('modal').close()
 $('current').textContent=name
 $('source').textContent=name==='Query analyzer'?'Pinecone search':sources[data.mode]
 $('export').hidden=name==='Query analyzer'||name==='Live monitor'
 $('nav').innerHTML=pages.map(p=>`<button data-page="${p}" class="${p===page?'active':''}">${icon(p)}${p}${p==='Findings'?'<small>'+findings.length+'</small>':''}</button>`).join('')
 if(name==='Live monitor'){
  $('source').textContent='External applications'
  showMonitor()
  window.scrollTo(0,0)
  return
 }
 if(name==='Query analyzer'){
  showQueryAnalyzer()
  window.scrollTo(0,0)
  return
 }
 const head=`<h1>${name==='Overview'?'Audit overview':name}<span class="tag">${sources[data.mode]}</span></h1><p>Reviewed as of ${esc(s.as_of)} · ${title(s.baselines.detector)} detector · ${events.length?esc(s.log_range.join(' to '))+' (UTC'+(s.utc_offset>=0?'+':'')+esc(s.utc_offset)+')':'No logged activity'}</p>`+(['external','queries'].includes(data.mode)?'<div class="sessionNote">Successful searches and supplied history only. No index inventory. <button class="link" id="returnAudit">Restore previous audit</button></div>':'')
 let body=''
 if(name==='Overview')body=overview()
 else if(name==='Relationships')body=relationshipPanel()
 else if(name==='Report')body=`<br>${card('<pre>'+esc(data.files['report.txt'])+'</pre>')}`
 else if(name==='Collections'){
  body='<br>'+card(table('Collection|Records|Requests|Zero vectors|Duplicates|Expired|Public emails',Object.entries(s.collections).map(([c,v])=>row([esc(c),fmt(v.records),fmt(v.events),...['zero_vector','duplicate_vector','expired','public_email'].map(m=>fmt(v.metrics[m]?.count))]))))
 }else{
  body=`<div class="tools"><input id="search" type="search" placeholder="Search ${name.toLowerCase()}" aria-label="Search entries">${name==='Findings'?'<select id="level" aria-label="Severity"><option value="">All severities</option>'+levels.map(l=>`<option value="${l}">${title(l)}</option>`).join('')+'</select>':''}${name==='Query log'?'<input type="date" id="day" aria-label="Log date">':''}<button id="clear">Clear filters</button></div><div class="card" id="results"></div>`
 }
 $('view').innerHTML=head+(name==='Findings'?findingCharts():'')+body
 if($('returnAudit'))$('returnAudit').onclick=restoreAudit
 window.scrollTo(0,0)
 if($('plot'))setupTimeline()
 if(name==='Relationships')setupRelationships(filter,day)
 if(name==='Query log'&&investigation&&filter===investigation.person.actor){
  const {person,day}=investigation
  const back=document.createElement('button')
  back.className='link back'
  back.textContent='← Return to '+person.actor+' · '+day
  back.onclick=()=>reviewActor(person,day)
  document.querySelector('.tools').before(back)
 }else investigation=null
 if(!$('search'))return
 let check=''
 if($('level')){
  $('level').value=filter
  $('breakdown').onclick=e=>{
   const control=e.target.closest('[data-severity],[data-check]')
   if(!control)return
   const {severity,check:key}=control.dataset
   if(severity)$('level').value=$('level').value===severity?'':severity
   if(key)check=key===check?'':key
   refresh()
  }
 }
 else $('search').value=filter
 if($('day'))$('day').value=day
 function refresh(offset=0){
  const q=$('search').value.toLowerCase()
  const matches=(...args)=>args.join(' ').toLowerCase().includes(q)
  let items,render
  if(page==='Findings'){
   items=findings.filter(f=>(!check||f.check===check)&&(!$('level').value||f.severity===$('level').value)&&matches(f.finding_id,subject(f),checks[f.check],title(f.area),f.check,f.explanation))
   $('breakdown').querySelectorAll('button').forEach(btn=>{
    btn.setAttribute('aria-pressed',btn.dataset.severity===$('level').value||btn.dataset.check===check)
   })
   $('matchCount').textContent=fmt(items.length)+' of '+fmt(findings.length)+' matching'
   render=findingTable
  }else if(page==='Actors'){
   items=actors.filter(a=>matches(a.actor,...a.principals))
   render=list=>table('Actor|Peak risk|Peak day|Flagged days|Peers',list.map(a=>row([`<button class="link">${esc(a.actor)}</button>`,fmt(a.risk),esc(a.day),a.days.filter(d=>d.flagged).length,a.peer_count],`data-a="${a.idx}"`)))
  }else{
   const exact=filter && $('search').value===filter
   items=events.filter(e=>(!$('day').value||$('day').value===e.day)&&(exact?e.actor===filter:matches(e.row,e.actor,e.c,e.op,e.via,e.timestamp)))
   render=list=>table('Row|Timestamp|Actor|Collection|Operation|Returned|Via',list.map(e=>row([e.row,esc(e.timestamp),esc(e.actor),esc(e.c),esc(e.op),fmt(e.n),esc(e.via)])))
  }
  $('results').innerHTML=render(items.slice(offset,offset+50))+`<div class="bar"><small>${items.length?offset+1:0}–${Math.min(offset+50,items.length)} of ${fmt(items.length)}</small><div class="actions"><button id="prev" ${offset?'':'disabled'}>Previous</button><button id="next" ${items.length<=offset+50?'disabled':''}>Next</button></div></div>`
  $('prev').onclick=()=>refresh(offset-50)
  $('next').onclick=()=>refresh(offset+50)
 }
 document.querySelector('.tools').oninput=()=>refresh()
 $('clear').onclick=()=>go(name)
 refresh()
}
function modal(label,body){
 $('modal').classList.remove('wide')
 $('dialogTitle').textContent=label
 $('content').innerHTML=body
 $('modal').showModal()
 $('modal').scrollTop=0
}
function detail(f){
 const account=f.entity_type==='actor'&&actors.find(a=>a.actor===f.entity_id)
 if(account)return reviewActor(account,f.observed_value.day)
 const steps=f.observed_value?.review_steps
 modal(checks[f.check]||f.check,`<div>${pill(f.severity)} &nbsp; ${esc(f.finding_id)} · ${title(f.area)}</div><h2>${esc(subject(f))}</h2>
 ${steps?'<ul>'+steps.map(t=>'<li>'+esc(t)+'</li>').join('')+'</ul>':'<p>'+esc(f.explanation)+'</p>'}
 <p>Confidence ${Math.round(f.confidence*100)}% · Evidence ${esc(f.evidence.join(', '))}</p>
 <details><summary>Review raw finding</summary><pre>${esc(data.files['findings.jsonl'].split('\n')[f.original])}</pre></details>
 ${f.entity_type==='actor'?'<button id="trace" class="primary">View matching requests</button>':''}`)
 if($('trace'))$('trace').onclick=()=>go('Query log',f.entity_id,f.observed_value.day)
}
document.addEventListener('click',e=>{
 const target=e.target.closest('[data-page],[data-level],[data-f],[data-a],[data-day]')
 if(!target)return
 const d=target.dataset
 if(d.page&&data)go(d.page)
 if(d.level)go('Findings',d.level)
 if(d.f)detail(findings[d.f])
 if(d.a)actor(actors[d.a])
 if(d.day)go('Query log','',d.day)
})
document.addEventListener('keydown',e=>{
 if(e.target.dataset.day&&e.key==='Enter')go('Query log','',e.target.dataset.day)
 if(e.key==='Escape')$('rail').classList.remove('open')
})
$('menu').onclick=()=>$('rail').classList.toggle('open')
$('close').onclick=()=>$('modal').close()
$('modal').onclose=()=>{$('content').replaceChildren();urls.forEach(url=>URL.revokeObjectURL(url));urls=[]}
$('export').onclick=()=>{
 modal('Export audit',Object.entries(data.files).map(([name,value])=>{
  const url=URL.createObjectURL(new Blob([value],{type:'text/plain;charset=utf-8'}))
  urls.push(url)
  return `<a download="${esc(name)}" href="${url}">${icon('down')}${esc(name)}</a>`
 }).join(''))
}
function displayAudit(result){
 data=result
 s=JSON.parse(data.files['scorecard.json'])
 events=data.events
 findings=data.files['findings.jsonl'].split('\n').filter(Boolean).map((line,original)=>({...JSON.parse(line),original}))
 findings.sort((a,b)=>levels.indexOf(a.severity)-levels.indexOf(b.severity)).forEach((f,idx)=>f.idx=idx)
 actors=s.actor_risk.map((a,idx)=>({...a,idx}))
}
async function run(form){
 const button=form?form.querySelector('.run'):$('reset')
 const old=button.innerHTML
 button.textContent='Running audit…'
 button.disabled=$('new').disabled=$('reset').disabled=$('close').disabled=true
 $('modal').oncancel=e=>e.preventDefault()
 try{
  const response=await (form?fetch('/api/audit',{method:'POST',body:new FormData(form),headers:{'X-Audit-Client':'dashboard'}}):fetch('/api/sample'))
  const result=await response.json()
  if(!response.ok)throw Error(result.detail||'Audit failed')
  displayAudit(result)
  previousAudit=null
  $('export').disabled=false
  go('Overview')
 }catch(error){
  if(form)$('error').textContent=error.message
  else modal('Could not load sample',esc(error.message))
 }finally{
  if(form)form.elements.key.value=''
  button.innerHTML=old
  button.disabled=$('new').disabled=$('reset').disabled=$('close').disabled=false
  $('modal').oncancel=null
 }
}
$('new').onclick=()=>{
 modal('New audit',$('setup').innerHTML)
 const form=$('auditForm'),mode=form.elements.mode
 mode.onchange=()=>{
  $('error').textContent=''
  form.elements.key.value=''
  form.elements.confirm.checked=false
  form.querySelectorAll('[data-modes]').forEach(block=>{
   block.hidden=!block.dataset.modes.split(' ').includes(mode.value)
   block.querySelectorAll('input,select').forEach(input=>input.disabled=block.hidden)
  })
 }
 mode.onchange()
 form.onsubmit=e=>{e.preventDefault();$('error').textContent='';run(form)}
}
$('reset').onclick=()=>run()
run()
