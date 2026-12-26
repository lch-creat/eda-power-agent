const {chromium}=require('playwright'),assert=require('node:assert/strict'),path=require('node:path')
;(async()=>{
 const b=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'})
 try{
  const p=await b.newPage({offline:true,viewport:{width:1260,height:900}})
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  await p.goto(require('node:url').pathToFileURL(path.resolve(process.argv[2])).href)
  assert.equal(await p.innerText('#status'),'复验通过')
  if(process.argv[3])await p.screenshot({path:process.argv[3]})
  const n=await p.locator('#parts button').count()
  assert(n>1)
  for(let i=0;i<n;i++){
   await p.locator('#parts button').nth(i).click()
   for(let k=0;k<3;k++){
    await p.locator('#modes button').nth(k).click()
    assert.equal(await p.locator('#plot polygon[stroke="#58edd3"]').count(),k===0?0:n-1)
    assert.equal(await p.locator('#plot polygon[stroke="#ffbf66"]').count(),k===2?0:n-1)
   }
  }
  await p.setViewportSize({width:390,height:840})
  await p.click('summary')
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
  assert.deepEqual(errors,[])
  console.log('Copy overlay, position, DRC and narrow-view UI OK')
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
