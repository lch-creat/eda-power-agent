// Run after tests/v07_browser_fixtures.py --out <fixtures>
const {chromium}=require('playwright')
const path=require('path'), {pathToFileURL}=require('url'), assert=require('assert/strict')
;(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'})
  try {
    const page=await browser.newPage()
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    const open=async dir=>{
      await page.goto(pathToFileURL(path.resolve(process.argv[2],dir,'voltreach_report.html')).href)
      await page.waitForFunction(()=>document.querySelectorAll('[data-mode]').length || document.body.innerText.includes('未定'),null,{timeout:3000}).catch(()=>{})
    }
    const answer=()=>page.locator('#capacityAnswer').textContent()
    await open('case_b')
    await page.waitForSelector('#headroom',{timeout:3000})
    assert.match(await answer(),/超过上界 350 mA/)
    assert.match(await answer(),/至少需降 250 mA/)
    const original=await page.locator('#formal').textContent()
    await page.fill('#keepMv','5')
    assert.match(await answer(),/419\.444/)
    await page.fill('#extraMa','-1')
    assert.match(await answer(),/非负/)
    await page.click('#clearMargin')
    assert.equal(await page.locator('#formal').textContent(),original)
    await page.click('[data-mode="0"]')
    assert.match(await answer(),/计划 0\.1 A/)
    assert.match(await answer(),/增加后还剩 1150 mA/)
    await page.click('[data-mode="1"]')
    assert.match(await answer(),/211\.111/)
    await open('source_cap')
    assert.match(await answer(),/没有可行区间/)
    for(const dir of ['v05_only','via_partial','v042_partial']){
      await open(dir)
      assert.equal(await page.isVisible('#headroom'),false)
    }
    assert.deepEqual(errors,[])
    console.log('Capacity browser checks OK')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
