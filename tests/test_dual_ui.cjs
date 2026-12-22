const {chromium}=require('playwright'),assert=require('node:assert/strict'),path=require('path')
const {dualBudget}=require(path.resolve('verify/dual_panel.js'))
const fs=require('fs'),D=JSON.parse(fs.readFileSync(process.argv[2],'utf8'))
const M=D.meshes.at(-1).matrix
let checks=0
for(let k=0;k<4;k++){
 const ports=[k>>1,2+(k%2)]
 for(let n=0;n<48;n++){
  const target=n%2,items=[0,1].map(i=>({a:(n+3*i)%7/2,v:D.spec.rails[i].source_v,low:D.spec.rails[i].source_v-.012,high:D.spec.rails[i].source_v+.006,cap:3.5}))
  const q=dualBudget(D.forward,M,items,ports,target)
  for(let step=0;step<=80;step++){
   const amps=items.map((t,i)=>i===target?step/20:t.a)
   const pass=items.every((t,i)=>{
    const v=t.v-(D.forward[i][1]*amps[i]+ports.reduce((s,j,l)=>s+amps[l]*M[j][ports[i]],0))/1000
    return amps[i]<=t.cap&&v>=t.low-1e-12&&v<=t.high+1e-12
   })
   assert.equal(pass,q.feasible&&step/20>=q.lo-1e-10&&step/20<=q.hi+1e-10);checks++
  }
 }
}
console.log('interval grid checks',checks)
;(async()=>{const b=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'})
try{const p=await b.newPage({viewport:{width:1450,height:1150}});p.setDefaultTimeout(3000);const errors=[];p.on('pageerror',e=>errors.push(e.message))
for(const file of process.argv.slice(3)){
 await p.goto(require('url').pathToFileURL(path.resolve(file)).href)
 await p.waitForSelector('#dTable button')
 assert.equal(await p.locator('#dTable button').count(),4)
 for(let k=0;k<4;k++){
  await p.locator('#dTable button').nth(k).click()
  for(let i=0;i<2;i++){
   const row=D.cases[k].targets[0].rows[i]
   assert.equal(await p.innerText('#dVout'+i),row.terminal_v.toFixed(6)+' V')
  }
 }
 assert.match(await p.innerText('#dTrial'),/0.499 mV/)
 await p.click('#dPreset button');assert.match(await p.innerText('#dCap'),/还可增加/)
 await p.fill('#dLimit0','1.3');assert.match(await p.innerText('#dCap'),/0.300 A/);assert.match(await p.innerText('#dTrial'),/电流超限/)
 await p.fill('#dAdd','-2');assert.match(await p.innerText('#dTrial'),/正增量/)
 await p.fill('#dAdd','1');await p.fill('#dLow1','3.299');assert.match(await p.innerText('#dTrial'),/欠压/)
 await p.click('#dOnly0');assert.equal(await p.innerText('#dVout1'),'关断')
 await p.click('#dBoth');await p.fill('#dA1','-1');assert(await p.isHidden('#dReport'))
 await p.click('#dReset');assert(await p.isVisible('#dReport'));await p.click('#dBottom')
 await p.selectOption('#dVary',{index:1});await p.fill('#dS0','');assert(await p.isHidden('#dReport'))
 await p.click('#dReset')
 if(await p.locator('#tabs').count()){
  for(const i of [0,1,2,3]){await p.locator('#tabs button').nth(i).click();assert(await p.locator('article').nth(i).isVisible())}
  await p.locator('#dTable button').nth(3).click()
  await p.locator('#dual').screenshot({path:path.join(path.dirname(file),'dual-preview.png')})
 }
 await p.setViewportSize({width:390,height:844})
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1))
 await p.setViewportSize({width:1450,height:1150})
 console.log('UI OK',path.basename(file))
}
assert.deepEqual(errors,[])
}finally{await b.close()}})()
