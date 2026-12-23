// The API key is never copied into the session, audit, or exported files.
let queryBusy=false, previousAudit=null, sessionGraph=null
let savedFields={},queryRuns=[],attachments={},selectedQuery=0,knownNamespaces=['__default__']

// Only translate the search arguments. Connection and identity stay outside JSON.
function parseSearchJSON(text){
 let q
 try{q=JSON.parse(text,(_,v)=>{
  if(typeof v==='number'&&!Number.isFinite(v))throw Error()
  return v
 })}catch{throw Error('Enter valid JSON with finite numbers and double-quoted field names.')}
 const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v)
 if(!object(q))throw Error('Enter one search object.')
 const allowed=['namespace','vector','id','record_id','top_k','topK','filter','includeMetadata']
 if(Object.keys(q).some(k=>!allowed.includes(k)))throw Error('Unsupported field. Use only '+allowed.join(', ')+'.')
 if(typeof q.namespace!=='string'||!q.namespace.trim()||['.','..'].includes(q.namespace.trim()))throw Error('Enter a namespace. Use __default__ for the default namespace.')
 if('topK' in q&&'top_k' in q)throw Error('Use either topK or top_k.')
 const k='top_k' in q?q.top_k:q.topK
 if(!Number.isInteger(k)||k<1||k>100)throw Error('Set topK to an integer from 1 to 100.')
 if(['vector','id','record_id'].filter(key=>key in q).length!==1)throw Error('Supply exactly one vector or document ID (id or record_id).')
 const result={namespace:q.namespace.trim(),top_k:String(k)}
 if('vector' in q){
  if(!Array.isArray(q.vector)||!q.vector.length||!q.vector.every(Number.isFinite))throw Error('Use a nonempty array of numbers for vector.')
  result.vector=JSON.stringify(q.vector)
 }else{
  const id=q.id??q.record_id
  if(typeof id!=='string'||!id.trim())throw Error('Use a nonempty string for id.')
  result.record_id=id.trim()
 }
 if('filter' in q){
  if(!object(q.filter))throw Error('Use a JSON object for filter.')
  result.filter=JSON.stringify(q.filter)
 }
 if('includeMetadata' in q&&q.includeMetadata!==true)throw Error('Omit includeMetadata or use true. Only classification metadata is requested for review.')
 return result
}

async function loadQueryNamespaces(){
 try{
  const response=await fetch('/api/query/namespaces')
  if(!response.ok)return
  const payload=await response.json()
  if(Array.isArray(payload.namespaces)&&payload.namespaces.length)knownNamespaces=payload.namespaces
 }catch{}
}

function saveQueryForm(){
 const f=$('queryForm')
 for(const name of ['host','namespace','actor','method','record_id','vector','top_k','filter','vector_field','classification','raw']){
  savedFields[name]=f.elements[name].value
 }
 f.elements.key.value=''
}

function restoreAudit(){
 if(previousAudit){
  displayAudit(previousAudit)
  previousAudit=null
 }
 go('Overview')
}

function showQueryAnalyzer(){
 $('view').innerHTML=`<h1>Query analyzer <span class="tag">Read-only</span></h1>
 <p>Search a Pinecone document index. Review ranked matches and access signals for each request.</p>
 <div class="queryGrid">
 <form class="card" id="queryForm" autocomplete="off">
  <div class="pair"><h2>New search</h2><small>Dense vector</small></div>
  <label>Index host<input name="host" placeholder="your-index.svc.region.pinecone.io" required></label>
  <label>Pinecone API key<input name="key" type="password" autocomplete="off" required placeholder="Cleared after each search"></label>
  <div class="row"><label>Namespace<select id="nsSelect" aria-label="Choose namespace"></select><input name="namespace" value="" placeholder="Enter custom namespace" required hidden style="margin-top:6px"></label>
  <label>Actor label<input name="actor" required placeholder="e.g. reviewer"></label></div>
  <div class="row"><label>Search using<select name="method"><option value="id">Stored document ID</option><option value="vector">Query vector</option><option value="json">Raw JSON</option><option value="batch">Batch file (.jsonl)</option></select></label>
  <label>Top K<input name="top_k" type="number" min="1" max="100" value="5" required></label></div>
  <label id="idBox">Document ID<input name="record_id" placeholder="ID in this namespace" required></label>
  <label id="vectorBox">Vector (JSON array)<textarea name="vector" rows="3" placeholder="[0.14, 0.26, 0.71]" required></textarea></label>
  <label id="batchBox" hidden>Queries file (.jsonl, up to 25 queries)<input type="file" name="queries" accept=".jsonl,.ndjson" required disabled><small>One JSON object per line with <code>actor</code>, <code>namespace</code>, <code>top_k</code>, and <code>vector</code> or <code>vector_record_id</code>. Optional: <code>filter</code>.</small></label>
  <label>Metadata filter (optional)<textarea name="filter" rows="2" placeholder='{"visibility":{"$eq":"private"}}'></textarea></label>
  <div id="rawBox" hidden>
   <label>Search JSON<textarea name="raw" rows="11" spellcheck="false" required></textarea></label>
   <small>Use namespace, topK (1–100), vector or id, and an optional filter. Keep keys outside JSON. Only classification metadata is requested.</small>
   <button type="button" id="checkRaw">Validate &amp; format</button>
   <p role="status" id="rawStatus"></p>
  </div>
  <details id="queryOptions"><summary>Fields, policy and prior activity</summary>
   <div class="row"><label>Vector field<input name="vector_field" value="embedding" required></label>
   <label>Classification field<input name="classification" value="classification" required></label></div>
   <label>Access policy (JSON)<input type="file" name="map" accept=".json"></label>
   <label>Prior activity log<input type="file" name="log" accept=".json,.jsonl,.ndjson,.tsv,.parquet,.csv"></label>
   <p>Use the same actor labels and physical namespace names as the log. Actor labels are supplied for analysis. The policy only flags results for review.</p>
  </details>
  <div id="queryFiles"></div>
  <p id="queryHint"></p>
  <div role="alert" id="queryError"></div>
  <button class="primary run" type="submit" id="sendQuery">${icon('Query analyzer')}Run search</button>
 </form>
 <div id="queryResult"></div>
 </div>
 <div id="sessionTable"></div>`
 const form=$('queryForm'),fields=form.elements
 const nsSelect=$('nsSelect'),nsInput=fields.namespace
 function renderNamespaceOptions(){
  const current=savedFields.namespace||nsInput.value||knownNamespaces[0]||'__default__'
  nsSelect.innerHTML=knownNamespaces.map(ns=>`<option value="${esc(ns)}">${esc(ns)}</option>`).join('')+'<option value="__custom__">Custom namespace…</option>'
  if(knownNamespaces.includes(current)){
   nsSelect.value=current
   nsInput.value=current
   nsInput.hidden=true
  }else{
   nsSelect.value='__custom__'
   nsInput.value=current
   nsInput.hidden=false
  }
 }
 nsSelect.onchange=()=>{
  if(nsSelect.value==='__custom__'){
   nsInput.hidden=false
   if(knownNamespaces.includes(nsInput.value))nsInput.value=''
   nsInput.focus()
  }else{
   nsInput.hidden=true
   nsInput.value=nsSelect.value
  }
 }
 for(const [name,val] of Object.entries(savedFields))fields[name].value=val
 renderNamespaceOptions()
 loadQueryNamespaces().then(()=>{if($('nsSelect')===nsSelect&&!savedFields.namespace){nsInput.value='';renderNamespaceOptions()}})
 function method(){
  const byId=fields.method.value==='id',raw=fields.method.value==='json',batch=fields.method.value==='batch'
  $('queryError').textContent=$('rawStatus').textContent=''
  $('rawBox').hidden=fields.raw.disabled=!raw
  $('batchBox').hidden=fields.queries.disabled=!batch
  for(const input of [nsSelect,fields.top_k,fields.filter]){
   input.closest('label').hidden=input.disabled=raw||batch
  }
  fields.actor.closest('label').hidden=fields.actor.disabled=batch
  nsInput.disabled=raw||batch
  if(raw&&!fields.raw.value)fields.raw.value=JSON.stringify({namespace:nsInput.value,vector:[1,1,3,4],topK:5},null,2)
  $('idBox').hidden=fields.record_id.disabled=!byId
  $('vectorBox').hidden=fields.vector.disabled=byId||raw||batch
  $('queryHint').textContent=batch?'Runs each JSONL query read-only in order (max 25). Attach policy & history below for full checks. Reads can consume read units.':raw?'Run search uses the namespace in the JSON. ID searches fetch the vector first. Reads can consume read units.':byId?'Fetches one stored vector, then searches the same namespace. Both reads can consume read units.':'Runs one search. Use the same dimension and embedding model as the stored vectors.'
 }
 fields.raw.oninput=()=>{$('rawStatus').textContent=$('queryError').textContent=''}
 $('checkRaw').onclick=()=>{
  try{
   const q=parseSearchJSON(fields.raw.value)
   fields.raw.value=JSON.stringify(JSON.parse(fields.raw.value),null,2)
   $('rawStatus').textContent='Valid structure · '+q.namespace+' · Top '+q.top_k+' · '+(q.vector?JSON.parse(q.vector).length+' dimensions':'Document ID')+' · No search sent'
  }catch(error){$('rawStatus').textContent=error.message}
 }
 fields.method.onchange=method
 method()
 function files(){
  $('queryFiles').innerHTML=Object.entries(attachments).map(([k,v])=>`<button type="button" class="link" data-unset="${k}">${k==='log'?'History':'Policy'} · ${esc(v.name)} ${icon('x')}</button>`).join('')
 }
 for(const k of ['map','log'])fields[k].onchange=()=>{
  if(fields[k].files.length)attachments[k]=fields[k].files[0]
  files()
 }
 $('queryFiles').onclick=e=>{
  const btn=e.target.closest('[data-unset]')
  if(btn){delete attachments[btn.dataset.unset];fields[btn.dataset.unset].value='';files()}
 }
 files()
 form.onsubmit=async e=>{
  e.preventDefault()
  if(queryBusy)return
  $('queryError').textContent=''
  const body=new FormData(form)
  body.delete('raw')
  const isBatch=fields.method.value==='batch'
  if(isBatch&&!fields.queries.files.length){
   $('queryError').textContent='Choose a .jsonl queries file.'
   return
  }
  if(!isBatch&&fields.method.value==='json'){
   try{
    const q=parseSearchJSON(fields.raw.value)
    for(const [name,value] of Object.entries(q))body.set(name,value)
    body.set('method',q.vector?'vector':'id')
   }catch(error){$('queryError').textContent=error.message;return}
  }
  const host=fields.host.value.trim().replace(/^https:\/\//,'').replace(/\/+$/,'')
  if(queryRuns.length&&host!==queryRuns[0].host){
   $('queryError').textContent='Clear the query session before switching indexes.'
   return
  }
  for(const [k,v] of Object.entries(attachments))body.set(k,v)
  body.set('session',JSON.stringify(queryRuns.map(q=>q.event)))
  saveQueryForm()
  queryBusy=true
  $('new').disabled=$('reset').disabled=true
  $('sendQuery').textContent=isBatch?'Running query batch…':'Searching Pinecone…'
  form.inert=true
  $('sessionTable').inert=true
  $('queryResult').inert=true
  try{
   const response=await fetch(isBatch?'/api/query/batch':'/api/query',{method:'POST',body,headers:{'X-Audit-Client':'dashboard'}})
   const result=await response.json()
   if(!response.ok)throw Error(result.detail||'Search failed.')
   if(isBatch){
    sessionGraph=result.graph
    for(const run of result.runs)selectedQuery=queryRuns.push({...run,host})-1
    if($('queryForm'))$('queryForm').elements.queries.value=''
   }else{
    const {graph,...run}=result
    sessionGraph=graph
    selectedQuery=queryRuns.push({...run,host})-1
   }
   renderQueries()
  }catch(error){
   $('queryError').textContent=error.message
  }finally{
   queryBusy=false
   form.inert=false
   $('sessionTable').inert=$('queryResult').inert=false
   $('new').disabled=$('reset').disabled=false
   $('sendQuery').innerHTML=icon('Query analyzer')+'Run search'
  }
 }
 renderQueries()
}

function renderQueries(){
 const run=queryRuns[selectedQuery]
 if(!run){
  $('queryResult').innerHTML=card(`<div class="queryIntro"><i>${icon('Query analyzer')}</i><h2>Review a search</h2>
   <p>Run a search to see document IDs, similarity scores, response time and reported read units.</p>
   <h3>What gets checked</h3>
   <p>Large unfiltered requests, new namespaces, repeated failures, sensitive matches and namespace permissions.</p>
   <p>Attach earlier activity for persistent risk scoring. This session only captures requests made here.</p></div>`)
  $('sessionTable').innerHTML=''
  return
 }
 const r=run.review,m=r.metrics,failed=r.status!=='success'
 const klass=failed?'high':r.review?'medium':''
 const status=failed?'Failed':r.review?'Review suggested':'No flags'
 const metrics=[['Matches',fmt(r.returned_count)],['Elapsed',fmt(m.elapsed_ms)+' ms'],['Search RU',fmt(m.search_ru)]]
 if('fetch_ru' in m)metrics.push(['Fetch RU',fmt(m.fetch_ru)])
 const warnings=r.checks.map(c=>`<div class="queryFlag"><div class="pair"><b>${title(c.check)}</b>${pill(c.severity)}</div><p>${esc(c.message)}</p></div>`).join('')
 const matches=table('Rank|Document ID|Score|Classification',run.hits.map((h,i)=>row([i+1,esc(h.id),Number.isFinite(h.score)?h.score.toFixed(5):'—',esc(h.classification)])))
 const risk=r.risk?.score
 const coverage=[
  r.policy_configured?'Actor policy supplied':'No policy for this actor',
  r.has_prior_access?'Prior namespace activity available':'No prior namespace activity for this actor',
  failed?'No results to classify':fmt(r.classification_count)+' of '+fmt(r.returned_count)+' results have classification metadata',
  risk==null?'Behavior score unavailable · '+fmt(r.history_days)+' prior active days':'Account-day risk '+fmt(risk)+' · threshold '+fmt(r.risk.threshold)
 ]
 $('queryResult').innerHTML=card(`<div class="querySummary">
  <div class="pair"><h2>Search #${r.query_number}</h2><span class="pill ${klass}">${status}</span></div>
  <p>${esc(r.actor)} · ${esc(r.namespace)} · Top ${r.top_k} · ${r.filtered?'Filtered':'Unfiltered'}</p>
  <div class="queryMetrics">${metrics.map(([label,n])=>`<div><small>${label}</small><b>${n}</b></div>`).join('')}</div>
  <small>Elapsed time includes network calls. A dash means unavailable.</small>
  ${failed?`<p class="queryFailure">${esc(r.error)}</p>`:''}
  <h3>Access review</h3>${warnings||'<p>No review rule fired on the available evidence.</p>'}
  <ul>${coverage.map(c=>`<li>${c}</li>`).join('')}</ul>
  </div>${failed?'':bar('Ranked matches')+(run.hits.length?matches:'<p class="empty">No documents matched this search.</p>')}`)
 $('sessionTable').innerHTML=card(bar('Query session',`<div class="actions"><button id="queryGraph" ${!queryRuns.some(q=>q.review.status==='success')?'disabled':''}>${icon('Relationships')}View graph</button><button id="saveQueries">Export session</button><button id="clearQueries">Clear</button></div>`)+
 table('Search|Time (UTC)|Actor|Namespace|Status|Matches|Flags',queryRuns.map(({review:v},i)=>row([`<button class="link" data-run="${i}">#${i+1} · Inspect</button>`,esc(v.timestamp.slice(11,19)),esc(v.actor),esc(v.namespace),title(v.status),fmt(v.returned_count),v.checks.length])).reverse()))
 $('sessionTable').onclick=e=>{
  const btn=e.target.closest('[data-run]')
  if(btn){selectedQuery=Number(btn.dataset.run);renderQueries();$('queryResult').scrollIntoView({block:'start'})}
 }
 $('queryGraph').onclick=()=>{
  if(!['external','queries'].includes(data.mode))previousAudit=data
  displayAudit(sessionGraph)
  go('Relationships')
 }
 $('clearQueries').onclick=()=>{
  if(!confirm('Clear the in-memory query session and attachments?'))return
  if(data.mode==='queries'&&previousAudit){displayAudit(previousAudit);previousAudit=null}
  queryRuns=[];sessionGraph=null;attachments={};savedFields={};selectedQuery=0
  fieldsClear()
 }
 function fieldsClear(){
  for(const name of ['log','map','key'])$('queryForm').elements[name].value=''
  go('Query analyzer')
 }
 $('saveQueries').onclick=()=>{
  const content=['events','query_reviews'].map(name=>{
   const value=queryRuns.map(q=>JSON.stringify(name==='events'?q.event:q.review)).join('\n')+'\n'
   const url=URL.createObjectURL(new Blob([value],{type:'application/x-ndjson'}))
   urls.push(url)
   return `<a href="${url}" download="${name}.jsonl">${icon('down')}${name}.jsonl</a>`
  }).join('')
  modal('Export query session',content)
 }
}
