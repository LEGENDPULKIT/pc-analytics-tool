const test = require('node:test')
const assert = require('node:assert/strict')
const {relationshipRoutes} = require('../web/relationships.js')

const base = {day:'2026-03-09', actor:'user:sam', via:'api', via_type:'service',
 group:'user', op:'fetch', c:'billing', n:100}
const events = [
 base, {...base,n:null}, {...base,day:'2026-03-08'}, {...base,actor:'user:ana'},
 {...base,group:'service',actor:'service:api',n:null}, {...base,c:'help',n:0}
]
const actors = [{actor:base.actor,days:[{day:base.day,flagged:true,score:15.1}]}]
const routes = filter=>relationshipRoutes(events,actors,filter)

test('shared services keep evidence separate by user, date and collection',()=>{
 const paths=routes({flagged:true})
 assert.equal(paths.length,2)
 assert.deepEqual(paths[0].rows,events.slice(0,2))
 assert.equal(paths[0].returned,100)
 assert.equal(paths[0].unknown,1)
 assert.equal(paths[1].returned,0)
 assert.equal(routes({date:'2026-03-08',flagged:true}).length,0)
 assert.equal(routes({}).flatMap(p=>p.rows).length,events.length)
})
test('a service without a user has no delegated identity or invented counts',()=>{
 const [direct]=routes({actor:'service:api'})
 assert.equal(direct.delegated,false)
 assert.equal(direct.returned,null)
 assert.equal(direct.alert,undefined)
})
test('filters intersect and empty logs have no paths',()=>{
 assert.equal(routes({caller:'api',collection:'billing',search:'ANA'}).length,1)
 assert.equal(routes({actor:'user:sam',date:base.day,collection:'billing'})[0].rows.length,2)
 assert.deepEqual(relationshipRoutes([],actors),[])
})
