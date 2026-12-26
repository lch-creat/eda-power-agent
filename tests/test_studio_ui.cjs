// Multi-stage, dual-rail archived workbench.
const {chromium}=require('playwright'),path=require('node:path'),assert=require('node:assert/strict')
;(async()=>{
 const b=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'})
 try{
  const p=await b.newPage({offline:true,viewport:{width:1360,height:1080}})
  p.setDefaultTimeout(4000)
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  await p.goto(require('node:url').pathToFileURL(path.resolve(process.argv[2])).href)
  const shot=async name=>{
   await p.locator('#boardTools').evaluate(e=>e.scrollIntoView())
   if(process.argv[3])await p.screenshot({path:path.join(process.argv[3],name+'.png')})
  }
  await p.click('#studio74')
  const n=await p.locator('#pick74 option').count()
  assert(n>10)
  assert(await p.locator('.bypass74').count()>=2)
  await shot('trace')
  let vias=0
  for(let i=0;i<n;i++){
   await p.selectOption('#pick74',{index:i})
   assert.equal(await p.locator('[data-copper]').count(),1)
   assert.match(await p.innerText('#geoDetail'),/5 mil/)
   vias+=await p.locator('[data-transition]').count()
  }
  assert(vias>0)
  await p.click('#neck74')
  await p.selectOption('#layer','2')
  assert.match(await p.innerText('#point'),/所选层/)
  await p.getByText('联合试排',{exact:true}).first().click()
  assert.equal(await p.inputValue('#layer'),'0')
  const count=await p.locator('#pick74 option').count()
  for(let i=0;i<count;i++){
   await p.selectOption('#pick74',{index:i})
   for(const mode of ['old','both','new']){
    await p.click('[data-compare='+mode+']')
    assert.equal(await p.locator('[data-plan]').getAttribute('data-plan'),mode)
   }
  }
  await p.click('[data-compare=both]');await shot('compare')
  const [file]=await Promise.all([p.waitForEvent('download'),p.click('#combined74')])
  const report=require('node:fs').readFileSync(await file.path(),'utf8')
  for(const s of ['双路工况','PCB 几何','原板铜路','试排草案','ΔX'])assert(report.includes(s))
  assert(!report.includes('file:///'))
  if(process.argv[4])await file.saveAs(process.argv[4])
  await p.fill('#margin74','50')
  assert(await p.locator('#combined74').isDisabled())
  await p.getByText('重新筛查',{exact:true}).click()
  assert.equal(await p.locator('[data-plan]').count(),0)
  await p.locator('#nav button').nth(3).click()
  await p.getByText('追踪回流',{exact:true}).first().click()
  assert.equal(await p.locator('[data-copper]').count(),1)
  await p.setViewportSize({width:390,height:844})
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
  await shot('route-mobile')
  assert.deepEqual(errors,[])
  console.log(n+' routes, '+count+' grouped plans, '+vias+' transitions, limits, views, export, mobile OK')
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
