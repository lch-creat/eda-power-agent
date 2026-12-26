const assert=require('node:assert/strict')
const {placementScreen,placementChanges,placementPlans}=require('../verify/placement.js')
const pad=(id,x,y,layer=1)=>({id,x,y,layer,rotation:0,pad:['RECT',10,10]})
const d={polylines:[{layer:11,polygon:['R',0,100,100,100,0,15]}],pads:[pad('a',20,40),pad('b',55,40)],owners:{a:'A',b:'B'},vias:[]}
const m=(ref,x=0,y=0)=>({ref,dx:x*.0254,dy:y*.0254})
const check=(...moves)=>placementScreen(d,moves).issues.length
assert.equal(check(m('A')),0)
assert(check(m('A',-15,-35)))
assert(check(m('A',30)))
assert(check(m('A',15),m('B',-15)))
assert.equal(check(m('A',30),m('B',30)),0)
assert(placementScreen(d,[m('A')],.6).issues.length)
assert(check(m('A'),m('A')))
d.pads[1].layer=2
assert.equal(check(m('A',35)),0)
d.vias.push({id:3,x:36,y:40,diameter:12})
assert(check(m('A',10)))
d.polylines=[]
assert.equal(placementScreen(d,[m('A')]).status,'未判定')
const a={ref:'A',x:0,y:0},b={ref:'B',x:10,y:0},c={ref:'C',x:20,y:0}
const loop={points:[a,b,c],kind:'loop',value:.508}
assert(Math.abs(placementChanges([loop],[m('A',15),m('B',-5)])[0].after-.381)<1e-9)
assert(!placementPlans(d,[],'X',0).best)
console.log('Board edge, opposite layer, simultaneous moves, via, margin, missing geometry and span OK')
