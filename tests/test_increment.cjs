const {assessIncrement}=require('../verify/dual_panel.js')
const assert=require('node:assert/strict')
const D={spec:{rails:[{net:'A'},{net:'B'}]},forward:[[10,10,10],[20,20,20]],meshes:[{matrix:[[10,5],[5,10]]}]}
const r=[{v:5,a:1,low:4.9,high:5.1,cap:2},{v:5,a:1,low:4.9,high:5.1,cap:2}]
function test(w=12.5,confirmed=true){
 return assessIncrement(D,r,[r[0],{...r[1],a:1.5}],1,[0,1],w,confirmed)
}
assert.equal(test().state,'CONDITIONAL')
assert.equal(test().interval_a[1],1.5)
assert.equal(test(12.499).state,'LIMIT_EXCEEDED')
assert.equal(test(null).state,'UNDETERMINED')
assert.equal(test(20,false).state,'UNDETERMINED')
assert.equal(test(-1).valid,false)
r[1].cap=null
assert.equal(test().state,'UNDETERMINED')
r[0].low=4.973
assert.equal(test().state,'LIMIT_EXCEEDED')
assert.ok(Math.abs(test().interval_a[1]-1.4)<1e-10)
r[0].low=4.9
D.forward[1][2]=70
assert.equal(test().state,'LIMIT_EXCEEDED')
r[0].a=0
assert.equal(test().range_v[0],null)
console.log('increment checks OK')
