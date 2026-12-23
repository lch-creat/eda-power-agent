// node tests/test_demo.cjs out/demo [screenshot-directory]
const {chromium}=require('playwright'),assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs')
const home=require('node:url').pathToFileURL(path.resolve(process.argv[2],'index.html')).href
;(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'})
 try{
  const p=await browser.newPage({viewport:{width:1360,height:900},offline:true})
  p.setDefaultTimeout(4200)
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  const shot=async name=>{
   if(!process.argv[3])return
   fs.mkdirSync(process.argv[3],{recursive:true})
   await p.screenshot({path:path.join(process.argv[3],name+'.png'),animations:'disabled'})
  }
  const open=async i=>{await p.goto(home);await p.locator('main a').nth(i).click()}
  await p.goto(home);assert.equal(await p.locator('main a').count(),3)
  await shot('home')
  await open(0)
  assert.match(await p.innerText('body'),/4\.866|16\.0/)
  await shot('joint')
  await open(1)
  await p.waitForSelector('#vr:not([hidden])')
  assert.match(await p.innerText('#vrReading'),/4.8320 V/)
  await shot('board')
  await p.locator('#vrAmp').evaluate(el=>{el.value=125;el.dispatchEvent(new Event('input'))})
  assert.match(await p.innerText('#vrState'),/试算/)
  assert.match(await p.innerText('#vrReading'),/4.8500 V/)
  await shot('after')
  await open(2)
  await p.locator('#auditTop button').first().click()
  assert.match(await p.innerText('#auditBody'),/6\.6000 V/)
  assert.match(await p.innerText('#auditBody'),/5\.0000 V/)
  await shot('compare')
  await p.click('text=看反馈原图')
  await p.click('#all');await shot('sheet')
  await p.click('#nav button:first-child')
  await p.click('.feedbackPlan summary')
  await p.click('text=按图纸恢复全部阻值')
  await p.fill('#fpTol','1')
  assert.equal(await p.locator('#fpResults strong').last().innerText(),'6.6 V')
  await p.locator('.feedbackPlan').evaluate(el=>el.scrollIntoView({block:'center'}))
  await shot('preview')
  await p.getByText('查看 FB 与 SW 最近位置',{exact:false}).click()
  assert.equal(await p.locator('#tracePair circle').count(),2)
  await shot('pcb')
  await p.setViewportSize({width:390,height:844})
  await p.goto(home)
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1))
  assert.deepEqual(errors,[])
  console.log('Offline demo UI OK')
 }finally{await browser.close()}
})()
