// Run from repo root: node tests/test_ground_choices.cjs <workbench/index.html>
const {chromium}=require('playwright'),assert=require('node:assert/strict')
const path=require('path'),fs=require('fs')
const file=path.resolve(process.argv[2])
const raw=fs.readFileSync(file,'utf8').replace(/\r\n/g,'\n')
const data=JSON.parse(raw.split('\nstartDual(').at(-1).split(');\n</script>')[0])
const {dualBudget}=require(path.resolve('verify/dual_panel.js'))
const count=data.spec.lugs.length
let checks=0
for(let i=0;i<count;i++)for(let j=count;j<2*count;j++)for(let k=0;k<16;k++){
 const ports=[i,j],vary=k%2,M=data.meshes.at(-1).matrix
 const r=data.spec.rails.map((x,l)=>({a:((k+3*l)%7+1)/2,v:x.source_v,low:x.source_v-.012,high:x.source_v+.006,cap:3.5}))
 const q=dualBudget(data.forward,M,r,ports,vary)
 for(let n=0;n<=80;n++){
  const a=r.map((x,l)=>l===vary?n/20:x.a)
  const valid=r.every((x,l)=>{
   const y=x.v-(a[l]*data.forward[l][1]+ports.reduce((s,p,m)=>s+M[p][ports[l]]*a[m],0))/1000
   return y>=x.low-1e-12&&y<=x.high+1e-12&&a[l]<=x.cap
  })
  assert.equal(valid,q.feasible&&q.lo-1e-10<=n/20&&n/20<=q.hi+1e-10)
  checks++
 }
}
;(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'})
 try{
  const page=await browser.newPage();page.setDefaultTimeout(5000)
  const errors=[];page.on('pageerror',e=>errors.push(e.message))
  await page.goto(require('url').pathToFileURL(file).href)
  await page.locator('#nav button').last().click()
  assert.equal(await page.locator('#dTable button').count(),count**2)
  for(const c of data.cases){
   for(const i of [0,1]){
    await page.locator('#targets button').nth(i).click()
    await page.selectOption('#dG'+i,c.lugs[i])
    assert((await page.innerText('#lugHint')).includes(c.lugs[i]))
   }
   const r=data.spec.rails[1]
   assert.deepEqual(await page.locator('#loopPins button').evaluateAll(bs=>bs.map(b=>b.dataset.pad)),
     [r.positive,r.out,c.lugs[1],r.reference])
   for(const i of [0,1])assert.equal(await page.innerText('#dVout'+i),
     data.spec.rails[i].amps?c.targets[0].rows[i].terminal_v.toFixed(6)+' V':'关断')
  }
  for(const i of [0,1]){
   await page.locator('#targets button').nth(i).click()
   const saved=await page.inputValue('#dG'+i)
   const r=data.spec.rails[i]
   for(const [j,pad] of [r.positive,r.out,saved,r.reference].entries()){
    await page.locator('#loopPins button').nth(j).click()
    assert.equal(await page.locator('#board [data-focus]').getAttribute('data-focus'),pad)
    await page.getByText('返回双路试算',{exact:true}).click()
    assert.equal(await page.inputValue('#dG'+i),saved)
   }
  }
  assert.deepEqual(errors,[])
  console.log(count**2,'pairs;',checks,'grid checks OK')
 }finally{await browser.close()}
})()
