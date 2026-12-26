const assert=require('node:assert/strict')
const {layoutCheck,layoutMove,layoutDelta,layoutHint,layoutRelated,layoutPriority}=require('../verify/layout_rules.js')
const pads=[['U','V',0,0],['C','V',100,0],['U','G',0,50],['C','G',120,50]]
const d={owners:Object.fromEntries(pads.map(([r],id)=>[id,r])),pads:pads.map(([ref,net,x,y],id)=>({id,net,x,y,layer:1,padNumber:id})),
 stages:[{chip:'U',switch:'S'}],review:{stages:[{chip:'U',fb:'F',spacing:{layer:2,p:[10,0],q:[10,10],mm:.254},
 distances:[{a:0,b:1,ref:'C',tag:'VIN 旁路',net:'V'},{a:2,b:3,ref:'C',tag:'地回路',net:'G'}]}]},
 loops:[{chip:'U',choices:[{cap:'C',terms:pads.map(([ref,net],i)=>({ref,net,ids:[i]}))}]}]}
const saved=JSON.stringify(d)
const {items:[gap,input,loop]}=layoutCheck(d)
const bulk={...input,id:9,best:{id:input.id},value:30}
assert.deepEqual(layoutPriority([input,bulk],new Map()),[input])
assert.deepEqual(layoutPriority([input,bulk],new Map([['input',5]])),[bulk])
assert.deepEqual(layoutPriority([gap],new Map([['gap',.1]])),[])
assert.equal(gap.value,.254)
assert.equal(layoutDelta(gap,.254),0)
assert(layoutDelta(gap,.5)<0)
assert(layoutDelta(input,1)<0)
for(const invalid of [0,-1,Infinity,NaN,null,'1'])assert.equal(layoutDelta(input,invalid),null)
assert.equal(input.value,120*.0254)
assert.equal(loop.value,130*.0254)
assert.equal(layoutHint(gap),null)
assert.equal(layoutMove(input,NaN,1),null)
const hint=layoutHint(input)
assert.deepEqual(hint,[-.5,0])
const moved=layoutMove(input,...hint)
assert(moved.every((p,i)=>Math.abs(p.mm-input.pairs[i].mm+.5)<1e-10))
const rel=layoutRelated([gap,input,loop],{id:input.id,dx:1,dy:0})
assert.equal(rel.length,1)
assert(rel[0].after>loop.value)
assert.equal(JSON.stringify(d),saved)
for(const change of [b=>b.pads.pop(),b=>b.pads.push(b.pads[1]),b=>b.owners[1]='other',b=>b.pads[1].net='G',b=>b.pads[1].x=NaN]){
 const b=JSON.parse(saved);change(b);const r=layoutCheck(b)
 assert.deepEqual(r.items.map(x=>x.kind),['gap'])
 assert(r.missing.length)
}
for(const change of [b=>b.mm=.3,b=>b.layer=12,b=>b.p=null,b=>b.q=[0,Infinity]]){
 const b=JSON.parse(saved);change(b.review.stages[0].spacing)
 assert(!layoutCheck(b).items.some(x=>x.kind==='gap'))
}
d.loops[0].choices[0].terms[0].ids.push(1)
assert(!layoutCheck(d).items.some(x=>x.kind==='loop'))
d.pads[3].x=-120
assert.equal(layoutHint(layoutCheck(d).items[1]),null)
assert.deepEqual(layoutCheck({pads:[],review:{stages:[]}}).items,[])
console.log('Layout: units, targets, previews, shared parts, immutability and incomplete geometry OK')
