out.copper=list(await eda.pcb_PrimitivePoured.getAll()).map(p=>({
 id:p.getState_PrimitiveId(), parent:p.getState_PourPrimitiveId(), layer:p.getState_Layer(),
 items:list(p.getState_PourFills()).map(f=>({id:f.id,fill:f.fill,width:f.lineWidth,path:f.path.getSourceStrictComplex()}))
}));
