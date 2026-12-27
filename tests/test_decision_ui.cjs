const {chromium}=require('playwright'),path=require('node:path'),assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'})
 try{
  const p=await browser.newPage({offline:true,viewport:{width:1360,height:940}})
  const errors=[]
  p.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
  p.setDefaultTimeout(5500)
  await p.goto(require('node:url').pathToFileURL(path.resolve(process.argv[2])).href)
  if(await p.locator('#studio74').isVisible()){
   await p.click('#studio74')
   await p.getByText('联合试排',{exact:true}).first().click()
  }else{
   assert(await p.locator('#choices78').isVisible())
   if(process.argv[4])await p.screenshot({path:process.argv[4]})
  }
  await p.selectOption('#quick78',{index:1})
  assert.equal(await p.locator('[data-option78="1"]').getAttribute('aria-pressed'),'true')
  const n=await p.locator('#pick74 option').count()
  let total=0
  for(let i=0;i<n;i++){
   await p.selectOption('#pick74',{index:i})
   const choices=p.locator('[data-option78]')
   const count=await choices.count()
   console.log(i,count,(await p.innerText('#choices78')).slice(0,160))
   const unique=new Set()
   for(let j=0;j<count;j++){
    await choices.nth(j).click()
    assert.equal(await choices.nth(j).getAttribute('aria-pressed'),'true')
    assert.equal(await p.locator('[data-plan]').count(),1)
    const [file]=await Promise.all([p.waitForEvent('download'),p.click('#download76')])
    const plan=JSON.parse(require('node:fs').readFileSync(await file.path(),'utf8'))
    unique.add(JSON.stringify(plan.moves))
    if(process.argv[3])await file.saveAs(path.join(process.argv[3],i+'-'+j+'.json'))
    assert.deepEqual(Object.keys(plan.moves),await p.locator('[data-pick]:checked').evaluateAll(ns=>ns.map(x=>x.dataset.pick)))
    total++
   }
   assert.equal(unique.size,count)
  }
  assert(total>=n)
  await p.selectOption('#pick74',{index:1})
  await p.locator('[data-option78]').first().click()
  await p.locator('[data-pick]').first().uncheck()
  assert.equal(await p.locator('[data-option78][aria-pressed=true]').count(),0)
  await p.locator('[data-option78]').nth(1).click()
  assert.equal(await p.locator('[data-pick]:not(:checked)').count(),0)
  await p.setViewportSize({width:390,height:840})
  await p.locator('[data-option78]').first().click()
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
  await p.fill('#margin74','50')
  assert.equal(await p.locator('#download76').count(),0)
  await p.getByText('重新筛查',{exact:true}).click()
  assert.equal(await p.locator('[data-option78]').count(),0)
  assert.equal(await p.locator('#download76').count(),0)
  assert.deepEqual(errors,[])
  console.log(total,'plans OK')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
