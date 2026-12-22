// One pin index shared by both drawings. Only embedded, verified documents use this UI.
function mountCrossProbe(host, data, onSelect) {
  const {parts,region:r,lines}=data;
  const byId=id=>host.querySelector('#cp'+id);
  const all=parts.flatMap((part,c)=>part.pins.map((p,i)=>({...p,c,i,ref:part.ref+'.'+p.num})));
  const W=r.maxX-r.minX,H=r.maxY-r.minY;
  const pinPoints=all.map(p=>({x:p.px,y:p.py}));
  for(const l of lines)pinPoints.push({x:l.x1,y:l.y1},{x:l.x2,y:l.y2});
  const ext=(key,min)=>pinPoints.reduce((t,p)=>min?Math.min(t,p[key]):Math.max(t,p[key]),pinPoints[0][key]);
  const xmin=ext('x',true),xmax=ext('x',false),ymin=ext('y',true),ymax=ext('y',false);
  const scale=1050/Math.max(100,xmax-xmin,(ymax-ymin)*1.75);
  const X=x=>55+(x-xmin)*scale,Y=y=>50+(ymax-ymin)*scale-(y-ymin)*scale;
  const pw=X(xmax)+55,ph=Y(ymin)+50;
  let k=0,zoom=1;
  const make=(tag,attrs={})=>{
    const el=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [key,val] of Object.entries(attrs))el.setAttribute(key,val);
    return el;
  };
  host.innerHTML=`<div class="cpBar"><label>器件 <select aria-label="选择联动器件" id="cpPart"></select></label>
    <label>引脚 <select aria-label="选择联动引脚" id="cpPin"></select></label>
    <button id="cpZoom" type="button">放大选中位置</button></div>
    <div class="cpInfo" id="cpRead" aria-live="polite"></div>
    <div class="cpBox"><div class="cpCaption">嘉立创原理图 · 器件所在区域</div><svg id="cpSheet" aria-label="原始图页"></svg></div>
    <div class="cpBox cpDark"><div class="cpCaption">PCB · 走线与焊盘中心　<span>选中引脚为橙色，同网为青色</span></div><svg id="cpBoard" aria-label="焊盘位置与同网走线"></svg></div>
    <div class="cpFoot" id="cpDetail"></div>`;
  const sheet=byId('Sheet'),pcb=byId('Board'),part=byId('Part'),pin=byId('Pin');
  const image=make('image',{x:0,y:0,width:W,height:H,preserveAspectRatio:'none'});
  image.setAttribute('href','data:image/png;base64,'+data.png);
  sheet.append(image);
  const tracks=lines.map(l=>{
    const line=make('line',{x1:X(l.x1),y1:Y(l.y1),x2:X(l.x2),y2:Y(l.y2),
      'stroke-width':Math.min(8,Math.max(1.5,l.width*scale)),'stroke-linecap':'round'});
    pcb.append(line);return line;
  });
  function clickable(parent,node,i,label){
    node.setAttribute('role','button');node.setAttribute('tabindex','0');
    node.setAttribute('aria-label',label);node.style.cursor='pointer';
    node.onclick=()=>select(i,true);
    node.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();e.stopPropagation();select(i,true)}};
    const title=make('title');title.textContent=label;node.append(title);parent.append(node);
    return node;
  }
  const outlines=parts.map((c,idx)=>{
    part.add(new Option(c.ref,idx));
    const x=[c.x,...c.pins.map(p=>p.x)],y=[c.y,...c.pins.map(p=>p.y)];
    const box=make('rect',{x:Math.min(...x)-r.minX-13,y:r.maxY-Math.max(...y)-13,
      width:Math.max(...x)-Math.min(...x)+26,height:Math.max(...y)-Math.min(...y)+26,
      rx:7,fill:'transparent','stroke-width':2.4});
    return clickable(sheet,box,all.findIndex(p=>p.c===idx),c.ref);
  });
  const points=all.map((p,i)=>{
    const a=clickable(sheet,make('circle',{cx:p.x-r.minX,cy:r.maxY-p.y,r:4.7,'stroke-width':1.5}),i,p.ref);
    const b=clickable(pcb,make('circle',{cx:X(p.px),cy:Y(p.py),r:8,'stroke-width':1.5}),i,p.ref);
    return [a,b];
  });
  const ring=make('circle',{r:15,stroke:'#ffbe6d','stroke-width':3,fill:'none','pointer-events':'none'});
  const arrow=make('path',{stroke:'#ffbe6d','stroke-width':3,fill:'none','pointer-events':'none'});
  pcb.append(ring,arrow);
  const setBox=(el,w,h,x,y)=>{
    const dw=w/zoom,dh=h/zoom;
    el.setAttribute('viewBox',[Math.max(0,Math.min(w-dw,x-dw/2)),Math.max(0,Math.min(h-dh,y-dh/2)),dw,dh].join(' '));
  };
  function select(index,notify=false){
    if(index<0||index>=all.length)return;
    k=index;
    const p=all[k];
    part.value=p.c;
    pin.replaceChildren(...all.flatMap((q,i)=>q.c===p.c?[new Option(q.num+' · '+(q.net||'空网络'),i)]:[]));
    pin.value=k;
    const same=q=>!!p.net&&q.net===p.net;
    outlines.forEach((o,i)=>o.setAttribute('stroke',i===p.c?'#dc6408':'transparent'));
    points.forEach(([a,b],i)=>{
      const col=i===k?'#ff9029':same(all[i])?'#28d5ba':'#819aac';
      a.setAttribute('fill',i===k||same(all[i])?col:'transparent');
      a.setAttribute('stroke',i===k?'#9c3c00':same(all[i])?'#057968':'transparent');
      b.setAttribute('fill',col);b.setAttribute('stroke',i===k?'white':'#153545');
    });
    tracks.forEach((t,i)=>t.setAttribute('stroke',same(lines[i])?'#35bfaa':'#40586c'));
    const x=X(p.px),y=Y(p.py);
    ring.setAttribute('cx',x);ring.setAttribute('cy',y);
    arrow.setAttribute('d','M'+(x+13)+' '+(y-13)+' l18 -18 h16');
    setBox(sheet,W,H,p.x-r.minX,r.maxY-p.y);setBox(pcb,pw,ph,x,y);
    byId('Read').textContent=p.ref+'  ·  '+(p.net||'空网络，未推断连接意图')+
      (p.net?'  ·  同网共 '+all.filter(same).length+' 脚':'')+'  ·  '+parts.length+' 个器件 / '+all.length+' 脚配对';
    byId('Detail').textContent='原图 ('+p.x+', '+p.y+') × 10 mil　↔　焊盘 ('+p.px+', '+p.py+') mil　·　ID '+p.padId;
    if(notify)onSelect(p.ref);
  }
  byId('Zoom').onclick=()=>{zoom=zoom===1?2.6:1;byId('Zoom').textContent=zoom===1?'放大选中位置':'显示全图';select(k)};
  part.onchange=()=>select(all.findIndex(p=>p.c===Number(part.value)),true);
  pin.onchange=()=>select(Number(pin.value),true);
  select(0);
  return {show:ref=>select(all.findIndex(p=>p.ref===ref)),current:()=>all[k].ref};
}
