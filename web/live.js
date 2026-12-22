let stream=null,liveState=null
function stopMonitor(){
 stream?.close()
 stream=null
 liveState=null
}
async function liveRequest(path,body){
 const options=body?{method:'POST',headers:{'X-Audit-Client':'dashboard'},body}:{}
 const response=await fetch('/api/live'+path,options)
 const result=await response.json()
 if(!response.ok)throw Error(result.detail||'Monitor request failed')
 return result
}
function showMonitor(){
 $('view').innerHTML=`<div class="pair"><h1>Live monitor <span id="streamStatus" class="tag">Connecting</span></h1>
 <button class="primary" id="connectApp" disabled>${icon('plus')}Connect app</button></div>
 <p>Only searches sent through this local gateway appear here. Direct Pinecone traffic is outside its view.</p>
 <div id="liveError" role="alert"></div><div id="liveTotals" class="stats"></div>
 <div class="card"><div class="bar"><h2>Incoming searches</h2><div class="actions">
 <button id="liveGraph" disabled>${icon('Relationships')}View graph</button><button id="saveFeed" disabled>${icon('down')}Export</button></div></div>
 <div class="liveTools"><input type="search" id="liveSearch" placeholder="Search app, actor or namespace" aria-label="Search live activity">
 <select id="liveScope" aria-label="Activity filter"><option value="">All activity</option><option value="flag">Flagged</option><option value="failed">Failed</option></select></div>
 <div id="liveRows"></div></div>
 <div id="liveApps" class="card"></div>
 <p class="hint" id="liveHint"></p>`
 $('liveSearch').oninput=renderFeed
 $('liveScope').onchange=renderFeed
 $('connectApp').onclick=connectApp
 $('liveGraph').onclick=async()=>{
  try{
   const result=await liveRequest('/graph')
   if(page!=='Live monitor')return
   if(!['external','queries'].includes(data.mode))previousAudit=data
   displayAudit(result)
   go('Relationships')
  }catch(e){if($('liveError'))$('liveError').textContent=e.message}
 }
 $('saveFeed').onclick=()=>{
  const url=URL.createObjectURL(new Blob([liveState.entries.slice().reverse().map(e=>JSON.stringify(e)).join('\n')+'\n'],{type:'application/x-ndjson'}))
  urls.push(url)
  modal('Export activity',`<a href="${url}" download="gateway-reviews.jsonl">${icon('down')}Gateway reviews</a>`)
 }
 const source=stream=new EventSource('/api/live/stream')
 source.onerror=()=>{if(stream===source)$('streamStatus').textContent='Reconnecting'}
 source.onmessage=async()=>{
  try{
   const state=await liveRequest('')
   if(stream!==source||liveState&&state.revision<liveState.revision)return
   liveState=state
   $('streamStatus').textContent='Live'
   $('liveError').textContent=''
   $('connectApp').disabled=false
   renderMonitor()
  }catch(e){if(stream===source)$('liveError').textContent=e.message}
 }
}

function renderMonitor(){
 const {entries,apps,host,history,policy,count,capacity}=liveState
 const flagged=entries.filter(e=>e.review).length
 const failed=entries.filter(e=>e.status==='failed').length
 const stats=[['activity','Searches',entries.length],['Actors','Connected apps',apps.length],
              ['Findings','Flagged',flagged],['shield','Failed',failed]]
 $('liveTotals').innerHTML=stats.map(([i,label,n])=>card(`<div class="stat"><span class="label"><i>${icon(i)}</i>${label}</span><b class="num">${fmt(n)}</b></div>`)).join('')
 $('saveFeed').disabled=!entries.length
 $('liveGraph').disabled=!entries.some(e=>e.status==='success')
 $('liveHint').textContent=`Showing the last ${entries.length} of ${fmt(count)} searches. Up to ${capacity} are held in memory until reset or server restart. Graph snapshots include successful searches and prior history.`
 $('liveApps').innerHTML=bar('Connected applications',host?'<button id="liveReset">Reset monitor</button>':'')+
 `<div class="liveBody"><code>POST ${location.origin}/api/v1/search</code>
 <p>${host?esc(host)+' · '+fmt(history)+' prior events · '+(policy?'Review policy loaded':'No review policy'):'Connect a server-side app to start monitoring.'}</p>
 ${apps.map((name,i)=>`<div class="pair liveApp"><b>${esc(name)}</b><button data-revoke="${i}">Revoke token</button></div>`).join('')}</div>`
 $('liveApps').onclick=async e=>{
  const revoke=e.target.closest('[data-revoke]')
  if(!revoke&&e.target.id!=='liveReset')return
  const app=revoke?apps[revoke.dataset.revoke]:null
  if(!confirm(app?'Revoke access for '+app+'?':'Revoke all app tokens and clear in-memory gateway history?'))return
  try{await liveRequest('/disconnect',JSON.stringify(app?{app}:{reset:true}))}
  catch(error){$('liveError').textContent=error.message}
 }
 renderFeed()
}

function renderFeed(){
 if(!liveState)return
 const search=$('liveSearch').value.toLowerCase(),scope=$('liveScope').value
 const rows=liveState.entries.filter(e=>
  (!scope||(scope==='flag'?e.review:e.status==='failed'))&&
  [e.app,e.identity,e.namespace].some(x=>x.toLowerCase().includes(search)))
 $('liveRows').innerHTML=rows.length?table('UTC|Application|Actor|Namespace|Top K|Matches|Elapsed|Risk|Review',rows.map(e=>{
  const failed=e.status==='failed'
  return row([`<button class="link" data-live="${e.query_number}">${e.timestamp.slice(11,19)} · #${e.query_number}</button>`,
   esc(e.app),esc(e.identity),esc(e.namespace),e.top_k,fmt(e.returned_count),fmt(e.metrics.elapsed_ms)+' ms',
   fmt(e.risk?.score),`<span class="pill ${failed?'high':e.review?'medium':''}">${failed?'Failed':e.review?'Flagged':'No flags'}</span>`],
   `data-live="${e.query_number}"`)
 })):`<div class="empty"><b>${liveState.entries.length?'No matching activity':'Waiting for searches'}</b><p>${liveState.entries.length?'Try another filter.':'Completed searches and upstream failures will appear automatically.'}</p></div>`
 $('liveRows').onclick=e=>{
  const id=e.target.closest('[data-live]')?.dataset.live
  const entry=liveState.entries.find(x=>String(x.query_number)===id)
  if(!entry)return
  const r=entry.risk
  modal('Search #'+id,`<h2>${esc(entry.identity)} via ${esc(entry.app)}</h2>
  <p>${esc(entry.namespace)} · ${esc(entry.timestamp)} · ${title(entry.status)}</p>
  <p>Top K ${entry.top_k} · ${entry.filtered?'Filtered':'Unfiltered'} · ${fmt(entry.returned_count)} matches</p>
  <p>${fmt(entry.metrics.elapsed_ms)} ms · ${fmt(entry.metrics.search_ru)} search RU ${entry.metrics.fetch_ru!=null?' · '+fmt(entry.metrics.fetch_ru)+' fetch RU':''}</p>
  <h2>Access review</h2>
  ${entry.checks.map(c=>`<div>${pill(c.severity)} <b>${title(c.check)}</b><p>${esc(c.message)}</p></div>`).join('')||'<p>No review rule fired.</p>'}
  <p>${entry.policy_configured?'Actor policy supplied':'No actor policy'} · ${entry.classification_count} classified matches</p>
  <h2>Account-day behavior</h2>
  <p>${r?.score!=null?'Risk '+r.score+' · Threshold '+r.threshold+' · Daily '+r.daily_score+' · Trend '+r.trend_score+' · Persistence '+r.persistence_score:'No score available for this request.'}</p>
  ${r?.reasons?.length?'<ul>'+r.reasons.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>':''}`)
 }
}

function connectApp(){
 const {host}=liveState
 modal('Connect a server application',`<form id="connectForm">
 <label>Application name<input required name="app" placeholder="search-service" maxlength="100"></label>
 <label>Pinecone document index host<input name="host" required placeholder="index.svc.region.pinecone.io" ${host?'readonly':''}></label>
 ${host?'':'<label>Prior activity log (optional)<input name="log" type="file"></label><label>Access policy (optional JSON)<input name="map" type="file" accept=".json"></label><p>Use prior UTC days, matching namespaces and up to 10,000 events.</p>'}
 <p>Give the generated token to your local server application. It must supply its own Pinecone key with each search. The token expires on revocation or server restart.</p>
 <div role="alert" id="appError"></div><button class="primary run">Generate app token</button></form>`)
 const form=$('connectForm')
 form.elements.host.value=host||''
 form.onsubmit=async e=>{
  e.preventDefault()
  const payload=new FormData(form)
  form.inert=true
  try{
   const result=await liveRequest('/connect',payload)
   if(!$('connectForm'))return
   $('content').innerHTML=`<label>Application token<input readonly type="password" id="appToken" autocomplete="off"></label>
    <button id="copyToken">Copy token</button><p>Save this as PINESCOPE_TOKEN in the application environment. It cannot be shown again after closing this dialog.</p>
    <pre>POST ${location.origin}/api/v1/search
Authorization: Bearer &lt;app token&gt;
Api-Key: &lt;Pinecone key&gt;
Content-Type: application/json</pre>
    <p>Use the Python example in examples/gateway_client.py. Only send a trusted end-user identity. Omitting actor attributes the query to the service.</p>`
   $('appToken').value=result.token
   $('copyToken').onclick=async()=>{
    try{await navigator.clipboard.writeText(result.token);$('copyToken').textContent='Copied'}
    catch{$('appToken').type='text';$('appToken').select()}
   }
  }catch(error){
   form.inert=false
   if($('appError'))$('appError').textContent=error.message
  }
 }
}
