// V0.4.2 补充模拟计数：直接加载 verify/pcb_js 的真实脚本体（仅内存模拟，无 EDA/无窗口）
const fs = require("fs");
const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor;
const REPO = require("path").resolve(__dirname, "..");
const body = f => fs.readFileSync(REPO + "/verify/pcb_js/" + f, "utf8").replaceAll("__ARGS__", "args");
const fakeTimeout = fn => fn();
let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; console.log("PASS", name); }
  else { fail++; console.log("FAIL", name, detail === undefined ? "" : JSON.stringify(detail)); }
}

function makeSyncEda(sc, calls) {
  let imported = false;
  const pcb = { uuid: "pcb", parentProjectUuid: "project" };
  const listOrNull = (key, arr) => sc[key] === "null" ? null : (sc[key] === "wrapped" ? { value: arr } : arr);
  const eda = {
    dmt_Project: {
      getReadyState: async () => {
        if (sc.timeout && imported) return "loading";
        return "ready";
      },
      getCurrentProjectInfo: async () => ({ uuid: "project" }),
    },
    dmt_Board: { getAllBoardsInfo: async () => [{ pcb, schematic: { uuid: "sch" } }] },
    dmt_Pcb: { getAllPcbsInfo: async () => [pcb] },
    dmt_EditorControl: { openDocument: async () => "tab", waitForDocumentReady: async () => true },
    pcb_Document: {
      importChanges: async () => {
        calls.imports++;
        imported = true;
        if (sc.mode === "throw") throw new Error("mock import failure");
        return sc.mode !== "false";
      },
      save: async () => {
        calls.saves++;
        if (sc.mode === "saveFail") return false;
        if (sc.postReadNull) calls.afterSave = true;
        return true;
      },
    },
  };
  for (const k of ["Component", "Pad", "Line", "Via", "Polyline"]) {
    eda["pcb_Primitive" + k] = {
      getAll: async () => {
        if (k === "Component" && calls.afterSave && sc.postReadNull) return null;
        const key = { Component: "components", Pad: "pads", Line: "lines", Via: "vias", Polyline: "polylines" }[k];
        if (k === "Component" || k === "Pad") return sc[key] === "wrapped" ? { value: [] } : [];
        return listOrNull(key, []);
      },
    };
  }
  return eda;
}

async function runSync(sc) {
  const calls = { imports: 0, saves: 0, afterSave: false };
  const eda = makeSyncEda(sc, calls);
  let result, err;
  try {
    result = await new AsyncFunction("eda", "args", "setTimeout", body("sync_pcb.js"))(
      eda, { projectUuid: "project", pcbUuid: "pcb" }, fakeTimeout);
  } catch (e) { err = e.message; }
  return { result, err, calls };
}

async function makeReadbackEda(sc, calls) {
  const pcb = { uuid: "pcb", parentProjectUuid: "project" };
  const eda = {
    dmt_Project: { getReadyState: async () => "ready", getCurrentProjectInfo: async () => ({ uuid: "project" }) },
    dmt_Board: { getAllBoardsInfo: async () => [{ pcb, schematic: { uuid: "sch" } }] },
    dmt_Pcb: { getAllPcbsInfo: async () => [pcb] },
    dmt_EditorControl: { openDocument: async () => "tab", waitForDocumentReady: async () => true },
    pcb_Layer: { getStackup: async () => ({ unit: "mil", layers: [] }), getAllLayers: async () => [] },
    pcb_Drc: { getCurrentRuleConfiguration: async () => ({ name: "mock", config: {} }) },
    pcb_Net: { getAllNetsName: async () => [] },
    pcb_Document: {
      getRatlines: async (opts) => {
        calls.ratCalls = (calls.ratCalls || 0) + 1;
        if (typeof sc.rat === "function") return sc.rat(opts, calls.ratCalls);
        return sc.rat;
      },
    },
    pcb_PrimitiveComponent: { getAll: async () => [] },
    pcb_PrimitivePad: { getAll: async () => sc.nullPads ? null : [] },
    pcb_PrimitiveLine: { getAll: async () => sc.nullLines ? null : [] },
    pcb_PrimitiveVia: { getAll: async () => [] },
    pcb_PrimitivePolyline: { getAll: async () => [] },
  };
  return eda;
}

async function runReadback(sc) {
  const calls = { ratCalls: 0 };
  const eda = await makeReadbackEda(sc, calls);
  let result, err;
  try {
    result = await new AsyncFunction("eda", "args", "setTimeout", body("readback_pcb.js"))(
      eda, { projectUuid: "project", pcbUuid: "pcb", skipDrc: true }, fakeTimeout);
  } catch (e) { err = e.message; }
  return { result, err, calls };
}

async function runApply(sc) {
  const calls = { modify: 0, lineCreate: 0, viaCreate: 0, polyCreate: 0, save: 0 };
  const pcb = { uuid: "pcb", parentProjectUuid: "project" };
  const comp = { getState_Designator: () => "U1", getState_PrimitiveId: () => "comp1" };
  const eda = {
    dmt_Project: { getReadyState: async () => "ready", getCurrentProjectInfo: async () => ({ uuid: "project" }) },
    dmt_Pcb: { getAllPcbsInfo: async () => [pcb] },
    dmt_EditorControl: { openDocument: async () => "tab", waitForDocumentReady: async () => true },
    pcb_PrimitiveComponent: {
      getAll: async () => sc.nullComponents ? null : [comp],
      modify: async () => { calls.modify++; },
    },
    pcb_PrimitiveLine: {
      getAll: async () => sc.nullLines ? null : (sc.existingLine ? [{}] : []),
      create: async () => { calls.lineCreate++; return { primitiveId: "L" }; },
    },
    pcb_PrimitiveVia: {
      getAll: async () => sc.nullVias ? null : [],
      create: async () => { calls.viaCreate++; return { primitiveId: "V" }; },
    },
    pcb_PrimitivePolyline: {
      getAll: async () => sc.nullPolys ? null : (sc.existingOutline ? [{ getState_Layer: () => 11 }] : []),
      create: async () => { calls.polyCreate++; return { primitiveId: "P" }; },
    },
    pcb_MathPolygon: { createPolygon: (a) => a },
    pcb_Document: { save: async () => { calls.save++; return true; } },
  };
  let result, err;
  try {
    result = await new AsyncFunction("eda", "args", "setTimeout", body("apply_plan.js"))(
      eda, {
        projectUuid: "project", pcbUuid: "pcb",
        placements: { U1: { x: 1, y: 2, rotation: 0 } },
        outline: [[0, 0], [10, 0], [10, 10], [0, 10]], outlineWidth: 10,
        tracks: [], vias: [], reset: !!sc.reset, save: false,
      }, fakeTimeout);
  } catch (e) { err = e.message; }
  return { result, err, calls };
}

(async () => {
  // ---------------- sync_pcb.js ----------------
  {
    const t = await runSync({ mode: "normal" });
    check("sync normal: ok=true, import=1 save=1", t.err === undefined && t.result.ok === true && t.calls.imports === 1 && t.calls.saves === 1, t);
    check("sync normal: flags", t.result.import_attempted === true && t.result.write_attempted === true && t.result.save_attempted === true && t.result.saved === true && t.result.stage === "done" && t.result.rollback_performed === false, t.result);
  }
  for (const key of ["lines", "vias", "polylines"]) {
    const sc = { mode: "normal" }; sc[key] = "null";
    const t = await runSync(sc);
    check("sync null " + key + ": refused, import=0 save=0", t.result && t.result.ok === false && t.result.refused === true && t.result.stage === "precheck_read" && t.calls.imports === 0 && t.calls.saves === 0 && t.result.import_attempted === false, { r: t.result, c: t.calls });
  }
  {
    const t = await runSync({ mode: "normal", lines: "wrapped", vias: "wrapped", polylines: "wrapped", components: "wrapped", pads: "wrapped" });
    check("sync wrapped {value:[]} accepted", t.result && t.result.ok === true && t.calls.imports === 1 && t.calls.saves === 1, t);
  }
  for (const mode of ["false", "throw"]) {
    const t = await runSync({ mode });
    check("sync import " + mode + ": fail, import=1 save=0", t.result && t.result.ok === false && t.result.stage === "import" && t.calls.imports === 1 && t.calls.saves === 0 && t.result.import_attempted === true && t.result.write_attempted === true && t.result.save_attempted === false && t.result.saved === false && t.result.partial_write_possible === true && t.result.rollback_performed === false, { r: t.result, c: t.calls });
  }
  {
    const t = await runSync({ mode: "saveFail" });
    check("sync save returns false: fail, import=1 save=1, save_attempted", t.result && t.result.ok === false && t.result.stage === "save" && t.calls.imports === 1 && t.calls.saves === 1 && t.result.save_attempted === true && t.result.saved === false && t.result.partial_write_possible === true, { r: t.result, c: t.calls });
  }
  {
    const t = await runSync({ mode: "normal", timeout: true });
    check("sync wait timeout: fail, import=1 save=0", t.result && t.result.ok === false && t.result.stage === "wait_timeout" && t.result.imported === true && t.result.import_attempted === true && t.result.save_attempted === false && t.calls.imports === 1 && t.calls.saves === 0 && t.result.partial_write_possible === true, { r: t.result, c: t.calls });
  }
  {
    const t = await runSync({ mode: "normal", postReadNull: true });
    check("sync post-read null: fail, saved=true, save_attempted", t.result && t.result.ok === false && t.result.stage === "post_read" && t.calls.imports === 1 && t.calls.saves === 1 && t.result.saved === true && t.result.save_attempted === true && t.result.partial_write_possible === false, { r: t.result, c: t.calls });
  }

  // ---------------- readback_pcb.js ----------------
  {
    const t = await runReadback({ rat: { items: [], hasMore: false } });
    check("readback normal ratlines: ok, 0", t.err === undefined && t.result.ok === true && Array.isArray(t.result.ratlines) && t.result.ratlines.length === 0 && t.result.ratlinesError === null, t);
  }
  {
    const t = await runReadback({ rat: { value: { items: [{ id: "r1" }], hasMore: false } } });
    check("readback wrapped ratlines: ok, 1 item", t.result && t.result.ok === true && t.result.ratlines.length === 1 && t.result.ratlinesError === null, t);
  }
  {
    const t = await runReadback({ rat: (o, n) => n === 1 ? { items: [{ id: "a" }], hasMore: true, nextCursor: "c2" } : { items: [{ id: "b" }], hasMore: false } });
    check("readback 2-page ratlines: 2 items", t.result && t.result.ok === true && t.result.ratlines.length === 2 && t.calls.ratCalls === 2, { r: t.result, c: t.calls });
  }
  {
    const t = await runReadback({ rat: { hasMore: false } });
    check("readback missing items: ratlines null + error", t.result && t.result.ok === true && t.result.ratlines === null && /items/.test(t.result.ratlinesError || ""), t.result);
  }
  {
    const t = await runReadback({ rat: { items: [] } });
    check("readback missing hasMore: ratlines null + error", t.result && t.result.ratlines === null && /hasMore/.test(t.result.ratlinesError || ""), t.result);
  }
  {
    const t = await runReadback({ rat: { items: [], hasMore: true } });
    check("readback hasMore without nextCursor: ratlines null + error", t.result && t.result.ratlines === null && /nextCursor/.test(t.result.ratlinesError || ""), t.result);
  }
  {
    const t = await runReadback({ rat: { items: [], hasMore: true, nextCursor: "same" } });
    check("readback >30 pages: ratlines null + error", t.result && t.result.ratlines === null && /30 页/.test(t.result.ratlinesError || "") && t.calls.ratCalls === 30, { r: t.result, c: t.calls });
  }
  {
    const t = await runReadback({ rat: { items: [], hasMore: false }, nullLines: true });
    check("readback null lines: ok=false, lines=null, error lines:", t.result && t.result.ok === false && t.result.lines === null && (t.result.errors || []).some(x => /^lines:/.test(x)), t.result);
  }
  {
    const t = await runReadback({ rat: { items: [], hasMore: false }, nullPads: true });
    check("readback null pads: ok=false, pads=null, error pads:", t.result && t.result.ok === false && t.result.pads === null && (t.result.errors || []).some(x => /^pads:/.test(x)), t.result);
  }

  // ---------------- apply_plan.js ----------------
  {
    const t = await runApply({ reset: true });
    check("apply reset: refused, 0 modify", t.result && t.result.ok === false && t.calls.modify === 0 && /reset/.test((t.result.errors || []).join()), t);
  }
  {
    const t = await runApply({ nullLines: true });
    check("apply null lines: refused precheck_read, 0 modify", t.result && t.result.ok === false && t.result.ok === false && t.result.guards === undefined && t.calls.modify === 0 && /lines/.test((t.result.errors || []).join()), t);
  }
  {
    const t = await runApply({ existingLine: true });
    check("apply existing line: refused existing_lines, 0 modify", t.result && t.result.ok === false && t.result.guard === "existing_lines" && t.calls.modify === 0, t);
  }
  {
    const t = await runApply({ existingOutline: true });
    check("apply existing outline: refused existing_outline, 0 modify", t.result && t.result.ok === false && t.result.guard === "existing_outline" && t.calls.modify === 0, t);
  }
  {
    const t = await runApply({});
    check("apply normal: ok, modify=1, no save (save:false)", t.err === undefined && t.result.ok === true && t.result.placed.length === 1 && t.calls.modify === 1 && t.calls.save === 0, t);
  }

  console.log("Total: " + (pass + fail) + " | PASS " + pass + " | FAIL " + fail);
  process.exitCode = fail ? 1 : 0;
})().catch(e => { console.error(e); process.exitCode = 2; });
