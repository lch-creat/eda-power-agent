const assert=require('node:assert/strict')
Object.assign(global,require('../verify/layout_rules.js'),require('../verify/placement.js'))
const {decisionSearch,decisionRisk,balancedGain}=require('../verify/decision78.js')
const point=(ref,x,y)=>({ref,x,y})
const pair=(a,b)=>({a,b,label:'return',mm:Math.hypot(a.x-b.x,a.y-b.y)*.0254})
const pairs=[pair(point('U1',0,0),point('C1',100,0)),pair(point('U1',0,10),point('C1',100,10))]
const x={kind:'input',chip:'U1',ref:'C1',points:pairs.flatMap(p=>[p.a,p.b]),pairs,value:2.54}
const move={ref:'C1',dx:-.25,dy:0}
assert(Math.abs(balancedGain(x,[move])-.25)<1e-8)
const bad=pair(point('U1',150,10),point('C1',100,10))
const divergent={...x,pairs:[pairs[0],bad]}
assert(balancedGain(divergent,[move])<0)
assert(decisionRisk([divergent],[move]))
const d={pads:[0,1].map(i=>({id:i,x:100,y:i*10,layer:1,rotation:0,pad:['RECT',4,4]})),owners:{0:'C1',1:'C1'},vias:[],polylines:[{layer:11,polygon:['R',-20,150,200,200,0]}]}
const run=()=>decisionSearch(d,[x],'U1',0)
const original=JSON.stringify(d)
const p=run()
assert(p.best&&p.best.score>0)
assert.equal(JSON.stringify(d),original)
assert.equal(p.best.key,run().best.key)
assert(p.choices.some(q=>q.name==='小幅移动'&&q.moves.every(m=>Math.hypot(m.dx,m.dy)<=.26)))
assert.equal(p.choices.length,new Set(p.choices.map(q=>q.key)).size)
d.bodies78={C1:{lock:true,box:[96,-4,104,14]}}
assert(!run().best)
d.bodies78.C1.lock=false
d.bodies78.U1={box:[0,-40,98,40],lock:true}
assert(!run().best)
console.log('Balanced endpoints, adverse leg, grid, distinct options, repeatability, locked and blocked OK')
