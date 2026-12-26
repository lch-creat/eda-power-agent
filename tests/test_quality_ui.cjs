const {chromium}=require('playwright'),assert=require('node:assert/strict')
;(async()=>{
 const b=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'})
 try{
  for(const file of process.argv.slice(2)){
   const p=await b.newPage({offline:true,viewport:{width:1260,height:920}})
   const errors=[]
   p.on('pageerror',e=>errors.push(e.message))
   await p.goto(require('node:url').pathToFileURL(require('node:path').resolve(file)).href)
   assert.deepEqual(errors,[])
   const metrics=p.locator('#metrics button'),n=await metrics.count()
   assert(n>0)
   console.log(await p.innerText('#summary77'))
   for(let i=0;i<n;i++){
    await metrics.nth(i).click()
    assert((await p.innerText('#traceInfo')).length>15)
    assert.equal(await p.locator('#plot polyline').count(),2)
   }
   for(const i of [0,2,1]){
    await p.locator('#modes button').nth(i).click()
    assert.equal(await p.locator('#plot polyline').count(),i===1?2:1)
   }
   await p.setViewportSize({width:390,height:840})
   await metrics.first().click()
   assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
   assert.deepEqual(errors,[])
   await p.close()
  }
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
