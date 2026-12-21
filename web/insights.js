// Build all visualizations from the current audit. A missing result count stays unknown.
function dailyActivity(log){
 const days=new Map()
 for(const e of log){
  if(!days.has(e.day))days.set(e.day,{day:e.day,requests:0,returned:null,unknown:0,alerts:[]})
  const d=days.get(e.day)
  d.requests++
  if(e.n==null)d.unknown++
  else d.returned=(d.returned??0)+e.n
 }
 return days
}
function shortDate(day){
 return new Date(day).toLocaleDateString('en-US',{timeZone:'UTC',month:'short',day:'numeric'})
}
const viewLink=(name,text)=>`<button class="link" data-page="${name}">${text}${icon('right')}</button>`
function overview(){
 const collections=Object.values(s.collections)
 const flagged=actors.filter(a=>a.days.some(d=>d.flagged))
 const records=collections.reduce((n,c)=>n+c.records,0)
 const stats=[
  ['Collections','Records',fmt(records),collections.length+' collections','Collections'],
  ['activity','Logged requests',fmt(events.length),dailyActivity(events).size+' active days','Query log'],
  ['Actors','Flagged actors',fmt(flagged.length),actors.length+' actors reviewed','Actors'],
  ['Findings','Findings',fmt(findings.length),findings.filter(f=>f.severity==='high').length+' high severity','Findings']
 ]
 const metrics=stats.map(([i,label,n,sub,p])=>`<button class="card stat" data-page="${p}">
   <span class="label"><i>${icon(i)}</i>${label}</span><strong class="num">${n}</strong><small>${sub}</small>
   <span class="jump">${icon('right')}</span></button>`).join('')
 const severity=levels.map((level,i)=>{
  const count=findings.filter(f=>f.severity===level).length
  return `<button class="key" data-level="${level}"><span class="dot" style="background:${colors[i]}"></span>${title(level)} <b>${count}</b></button>`
 }).join('')
 const controls=`<div class="switch" aria-label="Activity metric" role="group"><button data-metric="requests" aria-pressed="true">Requests</button><button data-metric="returned" aria-pressed="false">Records returned</button></div>`
 const timeline=bar('Activity timeline',controls)+`<div class="plot" id="plot"></div><div id="dayInfo"></div>`
 const queue=bar('Flagged actors',viewLink('Relationships','View graph'))+
  (flagged.length?`<div class="queue">${flagged.slice(0,8).map(actorPreview).join('')}</div>`:
   `<p class="empty">${events.length?'No actors reached the alert threshold.':'Include a query log to check account activity.'}</p>`)
 const priority=`<div class="bar"><h2>Priority findings</h2><div class="keys">${severity}</div>${viewLink('Findings','View all')}</div>`
 return `<div class="stats">${metrics}</div><div class="charts">${card(timeline)}${card(queue)}</div>${card(priority+findingTable(findings.slice(0,6)))}`
}

function actorPreview(a){
 const d=a.days.filter(t=>t.flagged).reduce((best,t)=>t.score>best.score?t:best)
 const finding=actorFinding(a,d.day)
 const level=finding?.severity||'medium'
 const persistent=d.persistence_score>0&&d.persistence_score>=d.threshold
 const caption=persistent?'Sustained activity':d.trend_score>=d.threshold?'Rising activity':'Activity change'
 const width=100*d.score/Math.max(1,d.threshold*2,d.score)
 const mark=100*d.threshold/Math.max(1,d.threshold*2,d.score)
 return `<button class="preview" data-review="${a.idx}" data-date="${d.day}">
  <span class="pair"><b>${esc(a.actor)}</b>${pill(level)}</span>
  <span class="muted">${shortDate(d.day)} · ${caption}</span>
  <span class="track"><span style="width:${width}%;background:${colors[levels.indexOf(level)]}"></span><i style="left:${mark}%"></i></span>
  <span class="pair"><span>Risk <b>${fmt(d.score)}</b> <span class="muted">/ threshold ${fmt(d.threshold)}</span></span><span class="openReview">Review ${icon('right')}</span></span>
 </button>`
}
function actorFinding(a,day){
 return findings.find(f=>f.entity_type==='actor'&&f.entity_id===a.actor&&f.observed_value?.day===day)
}
function setupTimeline(){
 const days=dailyActivity(events)
 for(const a of actors)for(const t of a.days)if(t.flagged)days.get(t.day)?.alerts.push(a)
 const series=[...days.values()].sort((a,b)=>a.day.localeCompare(b.day))
 const root=$('plot')
 let selected=series.find(d=>d.alerts.length)||series.at(-1)
 let metric='requests'
 const switches=document.querySelectorAll('[data-metric]')
 function updateDay(d){
  selected=d
  root.querySelectorAll('[data-point]').forEach(el=>el.classList.toggle('picked',el.dataset.point===d.day))
  $('dayInfo').innerHTML=`<div class="pair"><div><strong>${esc(d.day)}</strong> · ${fmt(d.requests)} requests · ${fmt(d.returned)} ${d.unknown?'known ':''}returns
   ${d.unknown?`<small> (${d.unknown} missing counts)</small>`:''}</div><button class="link" data-day="${d.day}">View log ${icon('right')}</button></div>
   ${d.alerts.length?`<div class="chips">${d.alerts.map(a=>`<button data-review="${a.idx}" data-date="${d.day}">${icon('Findings')}${esc(a.actor)}${icon('right')}</button>`).join('')}</div>`:''}`
 }
 function draw(){
  if(!series.length){
   root.innerHTML='<p class="empty">Include an application log to see activity over time.</p>'
   switches.forEach(el=>el.disabled=true)
   return
  }
  const last=series.at(-1)
  const start=Date.parse(series[0].day),span=Date.parse(last.day)-start
  const width=Math.max(218,root.clientWidth-40)
  const x=d=>36+(width-62)*(span?(Date.parse(d.day)-start)/span:.5)
  const max=series.reduce((m,d)=>Math.max(m,d[metric]??0),1)
  const unit=10**Math.floor(Math.log10(max/4))
  const tick=Math.max(1,Math.ceil(max/4/unit)*unit)
  const y=d=>174-145*(d[metric]??0)/(tick*4)
  const parts=[]
  let part=[]
  for(const d of series){
   if(d[metric]==null||(part.length&&Date.parse(d.day)-Date.parse(part.at(-1).day)>86400000)){
    if(part.length)parts.push(part)
    part=[]
   }
   if(d[metric]!=null)part.push(d)
  }
  if(part.length)parts.push(part)
  const lines=parts.map(segment=>{
   const points=segment.map(d=>x(d)+','+y(d)).join(' ')
   return `<polygon points="${x(segment[0])},174 ${points} ${x(segment.at(-1))},174" fill="url(#wash)"/>
    <polyline points="${points}" stroke="#07886c" fill="none" stroke-linejoin="round" stroke-width="2.7"/>`
  }).join('')
  const compact=new Intl.NumberFormat('en',{notation:'compact'})
  let prev=-100
  const grid=[0,1,2,3,4].map(i=>`<path d="M36 ${174-36.25*i}H${width-24}" stroke="#dce6e5" stroke-dasharray="3 4"/><text x="29" y="${178-36.25*i}" text-anchor="end">${compact.format(tick*i)}</text>`).join('')
  const points=series.map((d,i)=>{
   const label=d===last||x(d)-prev>56&&x(last)-x(d)>56
   if(label)prev=x(d)
   const warning=d.alerts.length>0
   const color=warning?'#d95644':'#07886c'
   const caption=`${d.day} · ${fmt(d[metric])} ${metric==='requests'?'requests':'known returns'} · ${d.alerts.length} flagged actor${d.alerts.length===1?'':'s'}`
   const left=i?(x(series[i-1])+x(d))/2:25
   const right=d===last?width-8:(x(series[i+1])+x(d))/2
   return `<g role="button" aria-label="${caption}" tabindex="${selected===d?0:-1}" data-point="${d.day}">
    <path class="guide" d="M${x(d)} 15V174" stroke="${color}" stroke-dasharray="3 3"/>
    ${warning?`<circle cx="${x(d)}" cy="${y(d)}" r="10" fill="#fce0da"/>`:''}
    <circle cx="${x(d)}" cy="${y(d)}" r="${warning?5:3}" fill="${d[metric]==null?'#ccd6dc':warning?color:'white'}" stroke="${color}" stroke-width="2"/>
    ${label?`<text x="${x(d)}" y="197" text-anchor="middle">${shortDate(d.day)}</text>`:''}
    <rect x="${left}" width="${right-left}" height="185" fill="transparent"><title>${caption}</title></rect></g>`
  }).join('')
  root.innerHTML=`<div class="chartKey"><span><i class="dot"></i>${metric==='requests'?'Requests':'Known returns'}</span><span><i class="dot alertDot"></i>Flagged day</span><small>Select a day</small></div>
  <svg viewBox="0 0 ${width} 206" aria-label="Daily activity. Use arrow keys to select dates."><defs><linearGradient id="wash" x2="0" y2="1"><stop stop-color="#29b78c" stop-opacity=".29"/><stop offset="1" stop-color="#29b78c" stop-opacity=".02"/></linearGradient></defs>${grid}${lines}${points}</svg>`
  const targets=[...root.querySelectorAll('[data-point]')]
  function choose(i){
   targets.forEach((t,j)=>t.setAttribute('tabindex',i===j?'0':'-1'))
   updateDay(series[i])
  }
  targets.forEach((el,i)=>{
   el.onclick=()=>choose(i)
   el.onkeydown=e=>{
    const j={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:series.length-1,Enter:i,' ':i}[e.key]
    if(!targets[j])return
    e.preventDefault()
    choose(j)
    targets[j].focus()
   }
  })
  updateDay(selected)
 }
 switches.forEach(el=>el.onclick=()=>{
  metric=el.dataset.metric
  switches.forEach(t=>t.setAttribute('aria-pressed',t===el))
  draw()
 })
 window.onresize=draw
 draw()
}

let investigation=null
function reviewActor(a,day){
 const history=s.baselines.actors[a.actor]
 const daily=dailyActivity(events.filter(e=>e.actor===a.actor))
 const dates=a.days
 if(!dates.length){
  modal(a.actor,'<p>No evaluated days for this actor.</p><button id="trace">View requests</button>')
  $('trace').onclick=()=>go('Query log',a.actor)
  return
 }
 const chosen=dates.find(t=>t.day===day)||dates.find(t=>t.day===a.day)||dates.at(-1)
 const max=dates.reduce((v,t)=>Math.max(v,t.score,t.threshold),1)*1.12
 const bars=dates.map((t,i)=>`<button class="riskBar" data-risk="${i}" aria-label="${t.day} risk ${fmt(t.score)} threshold ${fmt(t.threshold)}" title="${t.day} · Risk ${fmt(t.score)}">
   <span>${fmt(t.score)}</span>
   <span class="column"><i class="limit" style="bottom:${100*t.threshold/max}%"></i><i class="amount ${t.flagged?'over':''}" style="height:${100*t.score/max}%"></i></span>
   <small>${shortDate(t.day)}</small></button>`).join('')
 modal(a.actor,`<section class="riskSection"><div class="pair"><h2>Risk by day</h2><div class="chartKey"><span><i class="dot alertDot"></i>Flagged</span><span><i class="dash"></i>Threshold</span></div></div>
  <div class="riskBars">${bars}</div></section>
  <div id="diagnosis"></div><details class="scores"><summary>Daily score breakdown</summary>
  ${table('Day|Daily|Trend|Persistence|Risk|Threshold',dates.map(d=>row([esc(d.day),fmt(d.daily_score),fmt(d.trend_score),fmt(d.persistence_score),d.flagged?'<span class="pill high">'+fmt(d.score)+'</span>':fmt(d.score),fmt(d.threshold)])))}</details>
  <div class="pair footerActions"><button id="allActivity">All requests</button><button id="graphDay">View graph</button><button id="trace" class="primary">View matching requests</button></div>`)
 $('modal').classList.add('wide')
 const controls=[...document.querySelectorAll('[data-risk]')]
 function select(t){
  const f=actorFinding(a,t.day),d=daily.get(t.day)
  const base=history||{}
  const steps=f?.observed_value?.review_steps||[]
  const summary=t.score==null?'<p>There was insufficient history to score this day.</p>':steps.length?`<ul>${steps.map(text=>`<li>${esc(text)}</li>`).join('')}</ul>`:
   `<p>${esc(f?.explanation||t.explanation||(t.flagged?'Flagged for review.':'This day did not trigger an alert.'))}</p>`
  controls.forEach((btn,i)=>btn.setAttribute('aria-pressed',dates[i]===t))
  const scores=[['Daily',t.daily_score],['Trend',t.trend_score],['Persistence',t.persistence_score]]
  const result=d?.unknown?'Partial returns':'Records returned'
  $('diagnosis').innerHTML=`<div class="pair"><h2>${esc(t.day)}</h2>${f?pill(f.severity):t.score==null?'Unscored':t.flagged?'Flagged':'Below threshold'}</div>
   <div class="comparisons">
    <div><small>Risk score</small><strong>${fmt(t.score)}</strong><small>Threshold ${fmt(t.threshold)}</small></div>
    <div><small>Requests</small><strong>${fmt(d?.requests)}</strong><small>Usual median ${fmt(base.volume?.median)}</small></div>
    <div><small>${result}</small><strong>${fmt(d?.returned)}</strong><small>${d?.unknown?fmt(d.unknown)+' counts missing':'Usual median '+fmt(base.returned?.median)}</small></div>
   </div>
   <div class="scoreSplit">${scores.filter(([,n])=>n!=null).map(([name,n])=>`<span class="${n>=t.threshold?'trigger':''}">${name} <b>${fmt(n)}</b></span>`).join('')}</div>
   <h2>${t.flagged?'Why this day was flagged':'Daily activity'}</h2>${summary}
   ${f?`<details><summary>Evidence · ${esc(f.finding_id)}</summary><p>${esc(f.evidence.join(', '))}</p><pre>${esc(data.files['findings.jsonl'].split('\n')[f.original])}</pre></details>`:''}`
  $('trace').onclick=()=>trace(a,t.day)
  $('graphDay').onclick=()=>go('Relationships',a.actor,t.day)
 }
 function trace(person,date){
  investigation={person,day:dates[controls.findIndex(btn=>btn.getAttribute('aria-pressed')==='true')].day}
  go('Query log',person.actor,date)
 }
 $('allActivity').onclick=()=>trace(a,'')
 controls.forEach((btn,i)=>btn.onclick=()=>select(dates[i]))
 select(chosen)
 const active=controls[dates.indexOf(chosen)]
 active.parentElement.scrollLeft=active.offsetLeft-(active.parentElement.clientWidth-active.clientWidth)/2
}
function actor(a){reviewActor(a,a.day)}
function findingCharts(){
 const counts=levels.map(level=>findings.filter(f=>f.severity===level).length)
 let end=0
 const stops=counts.map((count,i)=>{
  const start=end
  end+=count*100/(findings.length||1)
  return `${colors[i]} ${start}% ${end}%`
 })
 const ring=`<div class="ring" style="background:${findings.length?'conic-gradient('+stops.join(',')+')':'#eef2f2'}"><div><b>${fmt(findings.length)}</b><small>Total</small></div></div>`
 const legend=levels.map((level,i)=>`<button data-severity="${level}"><span class="dot" style="background:${colors[i]}"></span>${title(level)} <b>${counts[i]}</b></button>`).join('')
 const distribution=Object.keys(checks).map(key=>[key,findings.filter(f=>f.check===key).length]).sort((a,b)=>b[1]-a[1])
 const peak=Math.max(1,distribution[0][1])
 const bars=distribution.map(([key,n])=>`<button data-check="${key}"><span>${checks[key]}</span><span class="meter"><i style="width:${100*n/peak}%"></i></span><b>${fmt(n)}</b></button>`).join('')
 return `<div id="breakdown">
  ${card(bar('Severity')+'<div class="distribution">'+ring+'<div>'+legend+'</div></div>')}
  ${card(bar('Findings by check','<small id="matchCount"></small>')+'<div class="checkBars">'+bars+'</div>')}
 </div><p class="hint">Select a severity or check to filter the table. Charts show the full audit.</p>`
}
document.addEventListener('click',event=>{
 const target=event.target.closest('[data-review]')
 if(target)reviewActor(actors[target.dataset.review],target.dataset.date)
})
