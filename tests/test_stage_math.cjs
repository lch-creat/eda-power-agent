const {ldoPoint}=require('../verify/stage_tools.js')
const assert=require('node:assert/strict')
const base={vin:5,out:3.3,amps:.2,drop:300,ig:.1,theta:80,ambient:25,tmax:125,limit:.5}
const test=q=>ldoPoint({...base,...q})
const close=(a,b)=>assert(Math.abs(a-b)<1e-10)
const r=test({})
for(const [key,value] of Object.entries({head:1.7,margin:1.4,spare:.3,load:.66,pass:.34,loss:.3405,rise:27.24,junction:52.24,thermal:72.76}))close(r[key],value)
for(const [k,v] of Object.entries({vin:0,ig:-1,ambient:-274,theta:0,amps:Infinity,out:NaN,drop:-1,limit:-1}))assert(test({[k]:v}).error)
assert.equal(test({vin:3.5}).loss,undefined)
assert.equal(test({amps:.51}).loss,undefined)
assert.equal(test({theta:null}).rise,null)
assert.equal(test({ig:null}).loss,null)
assert.equal(test({ambient:null}).junction,null)
assert.equal(test({drop:null}).margin,null)
assert.equal(test({tmax:45}).warnings.length,1)
close(test({amps:0}).loss,.0005)
close(test({vin:3.6}).margin,0)
for(let n=1;n<=200;n++){
 const v=3.7+n/100,a=n/500,ig=n/1000
 const t=test({vin:v,amps:a,ig})
 close(t.loss+t.load,v*(a+ig/1000))
}
console.log('LDO: 200 power balances, thermal and missing-input checks OK')
