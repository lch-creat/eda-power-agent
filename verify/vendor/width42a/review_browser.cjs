const {chromium}=require('playwright'),assert=require('node:assert'),path=require('path'),url=require('url')
;(async()=>{
 const b=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless:true,args:['--disable-background-networking']})
 try{
 const p=await b.newPage({viewport:{width:1366,height:860}});p.setDefaultTimeout(2200)
 let errors=[];p.on('pageerror',e=>errors.push(e.message));await p.route(/^https?:/,r=>r.abort())
 const open=async f=>{await p.goto(url.pathToFileURL(f).href);await p.waitForFunction(()=>document.querySelector('#formal')?.innerText.trim().length>0)}
 const root=process.argv[2],txt=id=>p.innerText('#'+id)
 await open(path.join(root,'..','V0.7-案例B交互报告.html'))
 const first=await txt('loads')
 console.log((await txt('formal')).slice(0,160),(await txt('worstinfo')).slice(0,150))
 assert(first.includes('4.8320')&&first.includes('4.8775'))
 for(let [i,v] of [[0,'4.9075'],[1,'4.8420'],[2,'4.8320']]){
 await p.click('[data-mode="'+i+'"]');let s=await txt('loads');assert(s.includes(v));if(i!==2)assert(!s.includes('4.8320'))
 }
 const slide=async v=>p.locator('#slider').evaluate((s,v)=>{s.value=v;s.dispatchEvent(new Event('input',{bubbles:true}))},v)
 await slide(120);console.log((await txt('loads')).slice(0,180));assert((await txt('formal')).includes('交互试算'))
 await p.click('#back');assert.equal(await txt('loads'),first)
 for(let n of ['edge_cap','v042_partial','target_a','upper_window']){
 await open(path.join(root,'03_场景报告',n,'voltreach_report.html'))
 let dis=await p.locator('#slider').isDisabled()||!await p.isVisible('#slider')
 console.log(n,dis,(await txt('formal')).slice(0,60))
 if(n==='edge_cap'||n==='v042_partial')assert(dis)
 }
 assert.deepEqual(errors,[]);console.log('PASS')
 }finally{await b.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1})
