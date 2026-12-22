out.owners={};
for(const c of out.components){
 const pads=list(await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.id));
 for(const pad of pads){
 const id=pad.getState_PrimitiveId();
 if(!id||Object.hasOwn(out.owners,id))return fail("INVALID_OWNER");
 out.owners[id]=c.designator;
 }
}
out.borders=list(await eda.pcb_PrimitivePour.getAll()).map(p=>({net:p.getState_Net(),layer:p.getState_Layer(),id:p.getState_PrimitiveId(),path:p.getState_ComplexPolygon().getSource()}));
