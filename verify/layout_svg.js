function geoMarks(svg,items){
 const used=[],r=unit*1.97
 for(const x of items){
  const p=x.kind==='gap'?{x:(x.main.a.x+x.main.b.x)/2,y:(x.main.a.y+x.main.b.y)/2}:x.main.b
  const color=geoColor(x),name=geoLabel(x)+' '+geoFmt(x.value)+' mm'
  let cx=p.x,cy=-p.y
  for(let i=0;i<180;i++){
   const dist=r*(1.75+Math.sqrt(i)*1.12),a=2.4*i-.75
   cx=Math.max(x0-r,Math.min(x0+w+r,p.x+dist*Math.cos(a)))
   cy=Math.max(y0-r,Math.min(y0+h+r,-p.y+dist*Math.sin(a)))
   if(used.every(([u,v])=>Math.hypot(u-cx,v-cy)>r*2.12))break
  }
  used.push([cx,cy])
  const g=elem(svg,'g',{'data-geo':x.id})
  elem(g,'line',{x1:p.x,y1:-p.y,x2:cx,y2:cy,stroke:color,'stroke-width':unit*.26})
  elem(g,'circle',{cx:p.x,cy:-p.y,r:unit*.7,fill:color,stroke:'#112c3b','stroke-width':unit*.16})
  elem(g,'circle',{cx,cy,r,fill:color,stroke:'#132d3f','stroke-width':unit*.23})
  elem(g,'text',{x:cx,y:cy,'text-anchor':'middle','dominant-baseline':'central',fill:'#102c38','font-size':r*(x.id>=100?.74:1),'font-weight':750},x.id)
  click(g,name,()=>geoFocus(x.id))
 }
}
function geoPaint(svg,x,allow){
 const moved=geoUI.preview?.pairs||[]
 const points=x.points.concat(moved.map(q=>q.b)),xs=points.map(p=>p.x),ys=points.map(p=>-p.y)
 const xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys)
 const size=Math.max(250,(xmax-xmin)*.88,(ymax-ymin)*1.12),r=size*.038
 svg.setAttribute('viewBox',[(xmin+xmax)/2-1.23*size,(ymin+ymax)/2-size,2.46*size,2*size].join(' '))
 const g=elem(svg,'g',{'pointer-events':'none','data-measurement':x.id})
 const colors=['#44eee3','#ffb443']
 if(x.kind==='gap'){
  x.points.forEach((p,i)=>{
   for(const f of D.regions||[])if(f.net===p.net&&f.layer===p.layer&&allow(f)){
    const d=f.rings.map(ring=>'M'+ring.map(([a,b])=>a+','+(-b)).join('L')+'Z').join('')
    elem(g,'path',{d,fill:colors[i],'fill-rule':'evenodd','fill-opacity':.28,stroke:colors[i],'stroke-width':r*.12})
   }
   for(const l of D.lines)if(l.net===p.net&&l.layer===p.layer&&allow(l))
    elem(g,'line',{x1:l.x1,y1:-l.y1,x2:l.x2,y2:-l.y2,stroke:colors[i],'stroke-width':l.width,'stroke-linecap':'round'})
  })
 }
 const dot=(p,c,ghost=false)=>elem(g,'circle',{cx:p.x,cy:-p.y,r:r*(ghost?1.25:.86),fill:'none',stroke:c,'stroke-width':r*.23})
 const placed=[]
 const caption=(p,t,c,offset)=>{
  let cx=p.x,cy=-p.y+offset*r
  const width=t.length*.43*r
  for(const [dx,dy] of [[0,0],[-1,0],[1,0],[-1,2],[1,-2],[0,4],[0,-4],[-1,-4],[1,4]]){
   cx=p.x+dx*(width+2*r);cy=-p.y+(offset+dy)*r
   if(placed.some(v=>Math.abs(v.x-cx)<v.width+width+r*.6&&Math.abs(v.y-cy)<1.6*r))continue
   if(points.every(v=>Math.abs(v.x-cx)>width+r||Math.abs(-v.y-cy+.4*r)>1.6*r))break
  }
  placed.push({x:cx,y:cy,width})
  if(cx!==p.x)elem(g,'line',{x1:p.x,y1:-p.y,x2:cx,y2:cy-r*.4,stroke:c,'stroke-width':r*.1})
  elem(g,'text',{x:cx,y:cy,'text-anchor':'middle',fill:c,'font-size':r*1.16,'font-weight':650,'paint-order':'stroke',stroke:'#092333','stroke-width':r*.34,'stroke-linejoin':'round'},t)
 }
 if(x.kind==='loop')for(const p of x.points)dot(p,'#87e6fb')
 for(const [i,q] of [...x.pairs,...moved].entries()){
  const ghost=i>=x.pairs.length,a=q.a,b=q.b,shade=ghost?'#eeaaff':q===x.main?geoColor(x):'#88ebef'
  elem(g,'line',{x1:a.x,y1:-a.y,x2:b.x,y2:-b.y,stroke:shade,'stroke-dasharray':r*.75+' '+r*.5,'stroke-width':r*.22})
  if(ghost){dot(b,shade,true);continue}
  const up=a.y>=b.y?-1:1
  for(const [j,p] of [a,b].entries()){
   const gap=x.kind==='gap',c=gap?colors[j]:shade
   dot(p,c)
   caption(p,gap?['FB','SW'][j]:p.ref+'.'+p.padNumber,c,(j?-up:up)*2.1+.35)
  }
 }
 $('point').textContent='#'+x.id+' · '+geoLabel(x)+'　'+(x.kind==='gap'?'青色 FB / 橙色 SW · 层 '+x.points[0].layer:'虚线为中心距，非走线')+'　'+geoFmt(x.value)+' mm'+(geoHit(x)?' · 超出自设目标':'')
}
