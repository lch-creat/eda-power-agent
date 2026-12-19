// V0.7 交互报告浏览器验收（无头 Edge/Chromium + Playwright-Core；离线，不访问网络、不启动 EDA）
// 用法：node tests/test_v07_browser.cjs <场景根目录> <截图输出目录>
// 场景根目录由 tests/v07_browser_fixtures.py 生成；依赖 playwright-core（可用 NODE_PATH 指定）。
'use strict';
const fs = require('fs'), path = require('path'), url = require('url');
let pw = null;
for (const m of ['playwright-core', 'playwright']) { try { pw = require(m); break; } catch (e) {} }
if (!pw) { console.error('需要 playwright-core 或 playwright（可用 NODE_PATH 指定 node_modules）'); process.exit(2); }
const ROOT = path.resolve(process.argv[2] || '.');
const SHOTS = path.resolve(process.argv[3] || path.join(ROOT, 'shots'));
fs.mkdirSync(SHOTS, { recursive: true });
const EDGE = process.env.EDGE_EXE || (fs.existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
  ? 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
  : 'C:/Program Files/Google/Chrome/Application/chrome.exe');
let pass = 0, fail = 0; const failures = [];
function check(name, cond, detail) {
  if (cond) { pass++; console.log('PASS ' + name); }
  else { fail++; const d = detail === undefined ? '' : ' :: ' + String(detail).slice(0, 500); console.log('FAIL ' + name + d); failures.push(name + d); }
}
function fileUrl(p) { return url.pathToFileURL(p).href; }
async function open(browser, file, opts = {}) {
  const page = await browser.newPage({ viewport: opts.viewport || { width: 1366, height: 950 } });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror', e => { errors.push(e.message); });
  await page.route(/^https?:/, r => r.abort());
  await page.goto(fileUrl(file));
  await page.waitForFunction(() => (document.getElementById('formal') && document.getElementById('formal').innerText.trim().length > 0) || (document.getElementById('msg') && document.getElementById('msg').innerText.trim().length > 0)).catch(() => {});
  await page.waitForTimeout(120);
  return { page, errors };
}
const txt = (page, sel) => page.locator(sel).innerText();
const exists = (page, sel) => page.locator(sel).count();
async function setSlider(page, v) {
  await page.evaluate(v => { const s = document.getElementById('slider'); s.value = v; s.dispatchEvent(new Event('input', { bubbles: true })); }, v);
}
async function shot(page, name) { await page.screenshot({ path: path.join(SHOTS, name + '.png'), fullPage: true }); }

(async () => {
  let l;
  const browser = await pw.chromium.launch({ executablePath: EDGE, headless: true, args: ['--disable-background-networking'] });
  try {
    // ===================== case_b 正式报告（FAIL / 退出 1） =====================
    const cbFile = path.join(ROOT, 'case_b', 'voltreach_report.html');
    {
      const { page: p, errors } = await open(browser, cbFile);
      check('case_b 无脚本错误', errors.length === 0, errors.join('; '));
      check('case_b 摘要校验通过', (await p.evaluate(() => REPORT_DIGEST_STATE)) === 'ok');
      check('case_b 无加载错误', (await txt(p, '#msg')).trim() === '');
      const initBanner = await txt(p, '#formal'), initLoads = await txt(p, '#loads'), initWorst = await txt(p, '#worstinfo'), initVerdict = await txt(p, '#verdictbody');
      check('case_b 默认工况双开为正式报告', initBanner.includes('V0.7 正式报告') && initBanner.includes('工程 FAIL') && initBanner.includes('工况 双开 · 未通过'));
      check('case_b 目标 B 区间与降低量', initBanner.includes('可行区间 [0, 1.25]') && initBanner.includes('至少降低 0.25 A') && initBanner.includes('最先触限 B:min_v'));
      check('case_b 正式明细区分总体/工况/违规', initVerdict.includes('工程正式结论 FAIL') && initVerdict.includes('当前工况 双开 · FAIL') && initVerdict.includes('未提供 source_max_a / edge_max_a'));
      check('case_b 源窗/负载窗为规格值', initVerdict.includes('源端窗口 4.9500–4.9500 V') && initVerdict.includes('A 4.8500–5.1500 V') && initVerdict.includes('B 4.8500–5.1500 V') && initVerdict.includes('反求目标 负载 B'));
      check('case_b 负载卡片数值', initLoads.includes('4.8775 V') && initLoads.includes('余量 27.5 mV') && initLoads.includes('4.8320 V') && initLoads.includes('欠压 18 mV') && initLoads.includes('正线 35 mV') && initLoads.includes('回流 37.5 mV') && initLoads.includes('正线 56 mV') && initLoads.includes('回流 62 mV'));
      check('case_b 绑定标记与目标（V0.8 文案修正：当前已欠压显示电压越限）', initLoads.includes('目标') && initLoads.includes('电压越限') && initLoads.includes('电压欠压 18 mV') && initLoads.includes('电压余量 27.5 mV'));
      check('case_b 最大单段压降与最先触限分别标注', initWorst.includes('最大单段压降：边 NE0005') && initWorst.includes('图元 98fadfac86941945') && initWorst.includes('27 mV') && initWorst.includes('最先触限：B:min_v（负载 B 电压下限）'));
      const cons = await p.evaluate(() => uiCons.map(c => ({ tag: c.tag, kind: c.kind, load: c.load, op: c.op, val: c.value_a, desc: c.description })));
      check('case_b 约束 4 条且负载编号精确（label.patch）', cons.length === 4 && cons.find(c => c.tag === 'A:max_v' && c.load === 'A' && c.kind === 'load_upper_voltage' && c.desc.includes('负载 A 端电压上限')) && cons.find(c => c.tag === 'B:max_v' && c.load === 'B') && !cons.some(c => String(c.load).endsWith(':')));
      check('case_b 约束明细行可见 4 行', (await exists(p, '#verdictbody tr[data-con]')) === 4);
      await shot(p, '01_case_b_双开');
      // 工况切换
      await p.click('[data-mode="0"]'); // 仅A
      let b = await txt(p, '#formal'), l = await txt(p, '#loads'), w = await txt(p, '#worstinfo');
      check('case_b 仅A 正式报告', b.includes('V0.7 正式报告') && b.includes('工况 仅A · 通过') && b.includes('当前 0 A 在区间内') && b.includes('目标当前关断'));
      check('case_b 仅A 卡片无残留（A 4.9075 PASS，B 关断）', l.includes('4.9075 V') && l.includes('余量 57.5 mV') && l.includes('关断') && !l.includes('欠压'));
      check('case_b 仅A 最大压降/触限同步', w.includes('最大单段压降：边 ') && !w.includes('边 NE0005') && w.includes('最先触限：B:min_v'));
      await shot(p, '02_case_b_仅A');
      await p.click('[data-mode="1"]'); // 仅B
      b = await txt(p, '#formal'); l = await txt(p, '#loads');
      check('case_b 仅B 正式报告', b.includes('工况 仅B · 未通过') && b.includes('至少降低 0.111111 A') && b.includes('可行区间 [0, 1.388889]'));
      check('case_b 仅B 卡片（A 关断，B 4.8420 欠压 8 mV）', l.includes('4.8420 V') && l.includes('欠压 8 mV') && l.includes('关断') && !l.includes('4.9075'));
      await shot(p, '03_case_b_仅B');
      await p.click('[data-mode="2"]'); // 恢复双开
      check('case_b 切回双开与初始一致', (await txt(p, '#formal')) === initBanner && (await txt(p, '#loads')) === initLoads && (await txt(p, '#worstinfo')) === initWorst);
      // 负载点击与路径明细
      await p.click('#loads .load:nth-child(2)');
      let d = await txt(p, '#loaddetail');
      check('case_b 点击负载 B 显示正线/回流/共用段', d.includes('负载 B 路径明细') && d.includes('正线 3 段') && d.includes('回流 3 段') && d.includes('共用段 2 段') && d.includes('PE0001（A+B）') && d.includes('NE0001（A+B）') && d.includes('A 10 mV'));
      await shot(p, '04_case_b_负载B路径');
      await p.click('#loads .load:nth-child(1)');
      d = await txt(p, '#loaddetail');
      check('case_b 点击负载 A 显示路径与 B 影响', d.includes('负载 A 路径明细') && d.includes('PE0002') && d.includes('NE0003') && d.includes('B 30 mV') && d.includes('共用段 2 段'));
      await p.click('#loads .load:nth-child(1)');
      check('case_b 再次点击取消聚焦', await p.isHidden('#loaddetail'));
      // 点击约束定位负载/路径
      await p.evaluate(() => { const i = uiCons.findIndex(c => c.tag === 'B:min_v'); document.querySelector('#verdictbody tr[data-con="' + i + '"]').click(); });
      let notice = await txt(p, '#notice'), fr = await p.evaluate(() => focus);
      check('case_b 点击 B:min_v 定位负载 B 及路径', fr === 'B' && notice.includes('负载 B 端电压约束') && notice.includes('3 正 + 3 回，共 6 段') && notice.includes('NE0005') && (await p.evaluate(() => D.edges[sel].id)) === 'NE0005');
      await p.evaluate(() => { const i = uiCons.findIndex(c => c.tag === 'A:max_v'); document.querySelector('#verdictbody tr[data-con="' + i + '"]').click(); });
      notice = await txt(p, '#notice'); fr = await p.evaluate(() => focus);
      check('case_b 点击 A:max_v 定位负载 A 及路径', fr === 'A' && notice.includes('负载 A 端电压约束') && notice.includes('共 6 段') && (await p.evaluate(() => D.edges[sel].served.includes('A'))));
      // 逐段表点击定位物理图元
      await p.evaluate(() => { document.getElementById('extra').open = true; });
      const rowCount = await p.locator('#rows tr').count();
      check('case_b 逐段表 10 行', rowCount === 10, rowCount);
      await p.click('tr[data-i="0"] button');
      let eid = await txt(p, '#eid'), ident = await txt(p, '#identity');
      check('case_b 行 PE0001 定位图元', eid === 'PE0001' && ident.includes('VIN') && ident.includes('800 × 40 mil') && ident.includes('图元 93e1f086bcf1e3ba') && ident.includes('一致'));
      const neIdx = await p.evaluate(() => D.edges.findIndex(e => e.id === 'NE0005'));
      await p.click(`tr[data-i="${neIdx}"] button`);
      eid = await txt(p, '#eid'); ident = await txt(p, '#identity'); const ename = await txt(p, '#ename');
      check('case_b 行 NE0005 定位底层回流图元', eid === 'NE0005' && ident.includes('图元 98fadfac86941945') && ename.includes('底层') && ename.includes('回流'));
      const allMatch = await p.evaluate(() => [...document.querySelectorAll('#rows tr')].map(tr => tr.lastElementChild.innerText).every(x => x === '一致'));
      check('case_b 逐段核对列全部一致', allMatch);
      check('case_b 图例含未核算', (await txt(p, '.legend')).includes('未核算') && (await txt(p, '.legend')).includes('正线') && (await txt(p, '.legend')).includes('回流'));
      // 滑块交互试算与恢复
      await setSlider(p, 120);
      b = await txt(p, '#formal'); l = await txt(p, '#loads');
      check('case_b 滑块 1.2A 进入交互试算', b.includes('交互试算（非正式结论）') && b.includes('原正式报告：工程 FAIL') && (await txt(p, '#flag')).includes('交互试算'));
      check('case_b 试算卡片（B 试算余量 3.6 mV，A 试算余量 33.5 mV）', l.includes('试算余量 3.6 mV') && l.includes('4.8536 V') && l.includes('试算余量 33.5 mV') && l.includes('4.8835 V') && l.includes('试算：正线'));
      check('case_b 试算卡片有余额时显示继续增流时先触限（41 号文案）', l.includes('继续增流时先触限') && !l.includes('试算触限') && !l.includes('已达边界'));
      const ti = await p.evaluate(() => { const t = trialInterval(D, trialSpecFor(D)); return { status: t.status, min: t.min_a, max: t.max_a, binding: t.binding }; });
      check('case_b 试算区间与引擎一致', ti.status === 'CONDITIONAL' && Math.abs(ti.max - 1.25) < 1e-9 && ti.binding.join(',') === 'B:min_v', JSON.stringify(ti));
      await setSlider(p, 125);
      l = await txt(p, '#loads');
      check('case_b 试算到边界（B 1.25A 余量 0）显示已达边界', l.includes('已达边界') && !l.includes('继续增流时先触限') && l.includes('试算余量 0 mV'));
      await shot(p, '05_case_b_交互试算1.2A');
      await p.click('#back');
      check('case_b 返回正式报告', (await txt(p, '#formal')) === initBanner && (await txt(p, '#loads')) === initLoads);
      await setSlider(p, 150);
      check('case_b 滑块回到原工况值自动回正式报告', (await txt(p, '#formal')).includes('V0.7 正式报告') && (await txt(p, '#loads')) === initLoads);
      await setSlider(p, 100);
      check('case_b 试算边界文字', (await txt(p, '#bound')).includes('试算电压边界 1.25 A（条件上限，非安全载流）'));
      await p.click('#apply');
      check('case_b 调至边界 1.25A', (await txt(p, '#amp')) === '1.25 A' && (await txt(p, '#loads')).includes('4.8500 V') && (await txt(p, '#formal')).includes('交互试算'));
      await shot(p, '06_case_b_试算边界1.25A');
      await p.click('#back');
      // 最坏段 + 加宽试算
      await p.click('#worst');
      check('case_b 定位最大压降段', (await txt(p, '#eid')) === 'NE0005' && (await txt(p, '#identity')).includes('98fadfac86941945'));
      await p.fill('#width', '80'); await p.click('#simulate');
      let diff = await txt(p, '#diff'), bb = await txt(p, '#formal');
      check('case_b 加宽试算只影响对比不改卡片', diff.includes('试算 NE0005 所属整条走线改为 80 mil') && diff.includes('118 → 99.44 mV') && diff.includes('4.8506 V') && diff.includes('余量 0.56 mV') && bb.includes('V0.7 正式报告') && bb.includes('非正式') && (await txt(p, '#loads')) === initLoads);
      await shot(p, '07_case_b_加宽试算');
      await p.click('#undo');
      check('case_b 重置对比', (await txt(p, '#diff')).includes('选一段铜线'));
      // 图层切换
      await p.click('[data-layer="1"]'); let n = await p.locator('#board [data-edge]').count();
      await p.click('[data-layer="2"]'); let n2 = await p.locator('#board [data-edge]').count();
      await p.click('[data-layer="0"]'); let n0 = await p.locator('#board [data-edge]').count();
      check('case_b 图层切换 顶层5/底层5/双层10', n === 5 && n2 === 5 && n0 === 10, [n, n2, n0]);
      // 底图叠加
      const png = Buffer.from(await p.evaluate(() => { const c = document.createElement('canvas'); c.width = 500; c.height = 400; const g = c.getContext('2d'); g.fillStyle = '#123'; g.fillRect(0, 0, 500, 400); return c.toDataURL('image/png').split(',')[1]; }), 'base64');
      await p.setInputFiles('#photo', { name: 'board.png', mimeType: 'image/png', buffer: png });
      await p.waitForSelector('#board image');
      check('case_b 叠加底图', (await txt(p, '#mapnote')).includes('已叠加用户底图') || (await txt(p, '#mapnote')).includes('已叠加用户板图'));
      await p.click('#clear');
      check('case_b 移除底图', (await exists(p, '#board image')) === 0);
      // EDA 定位（离线仅坐标/图元）
      await p.click('#locate');
      notice = await txt(p, '#notice');
      check('case_b 离线 EDA 定位只给坐标/图元', notice.includes('图元 98fadfac86941945') && notice.includes('自动定位需用随包工具'));
      // 重置
      await p.click('#reset');
      check('case_b 恢复初始值', (await txt(p, '#formal')) === initBanner && (await txt(p, '#loads')) === initLoads);
      // 导入工程数据（同一对文件）
      await p.setInputFiles('#upload', [path.join(ROOT, 'case_b', 'snapshot.json'), path.join(ROOT, 'case_b', 'result.json')]);
      await p.waitForFunction(() => document.getElementById('project').options.length === 2);
      check('case_b 导入同板报告成功', (await p.evaluate(() => document.getElementById('project').selectedOptions[0].textContent)).includes('导入') && (await txt(p, '#msg')).trim() === '' && (await txt(p, '#formal')).includes('V0.7 正式报告') && (await txt(p, '#loads')) === initLoads);
      // 改后对比（同一对）与错配拒绝（同快照不同端点）
      await p.setInputFiles('#pair', [path.join(ROOT, 'case_b', 'snapshot.json'), path.join(ROOT, 'case_b', 'result.json')]);
      await p.waitForFunction(() => document.getElementById('diff').innerText.includes('改后工程'));
      check('case_b 改后对比同版显示', (await txt(p, '#diff')).includes('改后工程（对比；非本报告正式结论）') && (await txt(p, '#formal')).includes('非正式'));
      await p.click('#undo');
      await p.setInputFiles('#pair', [path.join(ROOT, 'case_b', 'snapshot.json'), path.join(ROOT, 'endpoint_swap', 'result.json')]);
      await p.waitForFunction(() => document.getElementById('msg').innerText.includes('导入失败'));
      check('case_b 错配（同快照不同端点）拒绝', (await txt(p, '#msg')).includes('端点、工程或负载不一致') && (await exists(p, '#diff')) > 0 && !(await txt(p, '#diff')).includes('改后工程'));
      await p.setInputFiles('#upload', [path.join(ROOT, 'case_b', 'snapshot.json'), path.join(ROOT, 'v042_partial', 'result.json')]);
      await p.waitForFunction(() => document.getElementById('msg').innerText.includes('快照哈希') || document.getElementById('msg').innerText.includes('导入失败'));
      check('case_b 错板（快照与报告哈希不符）拒绝', (await txt(p, '#msg')).includes('快照哈希或工程身份'));
      check('case_b 导入拒绝后原报告保留', (await p.evaluate(() => document.getElementById('project').options.length)) === 2 && (await txt(p, '#loads')) === initLoads);
      check('case_b 全程无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== 注入与摘要篡改 =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'case_b', 'injection.html'));
      check('injection 无脚本执行', errors.length === 0 && (await p.evaluate(() => window.__xss === undefined)));
      check('injection 选项文本按字面转义显示', (await p.evaluate(() => document.getElementById('project').options[0].textContent)).includes('<img src=x onerror='));
      check('injection 未注入 DOM 元素/脚本', (await exists(p, '#project img')) === 0 && (await p.evaluate(() => document.scripts.length)) === 1 && (await txt(p, '#formal')).includes('V0.7 正式报告'));
      await p.close();
    }
    {
      const good = fs.readFileSync(cbFile, 'utf8');
      const m = good.match(/REPORT_B64="([A-Za-z0-9+/=]+)"/);
      const b64 = m[1];
      const pos = Math.floor(b64.length / 2);
      const alt = b64[pos] === 'A' ? 'B' : 'A';
      const bad = good.replace(b64, b64.slice(0, pos) + alt + b64.slice(pos + 1));
      const badFile = path.join(SHOTS, 'tampered_case_b.html');
      fs.writeFileSync(badFile, bad, 'utf8');
      const { page: p } = await open(browser, badFile);
      check('tamper 摘要不一致时拒绝显示正式判定', (await p.isVisible('#integrity')) && (await txt(p, '#integrity')).includes('报告完整性校验失败') && (await txt(p, '#msg')).includes('报告数据校验失败') && (await txt(p, '#formal')).trim() === '' && (await exists(p, '#loads .load')) === 0);
      await p.close();
    }

    // ===================== window_pass（PASS，非默认窗口，试算可改电压） =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'window_pass', 'voltreach_report.html'));
      let b = await txt(p, '#formal'), l = await txt(p, '#loads');
      check('window_pass 正式报告 PASS', b.includes('V0.7 正式报告') && b.includes('工程 PASS') && b.includes('工况 双开 · 通过') && b.includes('退出码 0') && b.includes('当前 1.5 A 在区间内'));
      check('window_pass 非默认窗口生效', b.includes('4.85') === false && (await txt(p, '#verdictbody')).includes('源端窗口 5.0000–5.0000 V') && (await txt(p, '#verdictbody')).includes('A 4.8500–5.2000 V') && (await txt(p, '#verdictbody')).includes('B 4.8500–5.2000 V'));
      check('window_pass 卡片数值', l.includes('4.9275 V') && l.includes('余量 77.5 mV') && l.includes('4.8820 V') && l.includes('余量 32 mV'));
      check('window_pass 试算默认取规格值而非 4.95', (await p.inputValue('#vin')) === '5.0000' && (await p.inputValue('#vmin')) === '4.8500' && !(await p.isDisabled('#slider')) && !(await p.isDisabled('#vin')));
      await shot(p, '08_window_pass_默认');
      // 修改试算电压并应用
      await p.fill('#vin', '5.1000'); await p.fill('#vmin', '4.9000'); await p.click('#voltapply');
      b = await txt(p, '#formal'); l = await txt(p, '#loads');
      check('window_pass 改源端/最低进入交互试算', b.includes('交互试算（非正式结论）') && b.includes('原正式报告：工程 PASS') && l.includes('试算余量'));
      await shot(p, '09_window_pass_改压试算');
      // 非法输入保留原值
      await p.fill('#vin', '4.8000'); await p.fill('#vmin', '4.9000'); await p.click('#voltapply');
      check('window_pass 非法电压被拒并保留', (await txt(p, '#msg')).includes('源端电压必须高于最低电压') && (await p.inputValue('#vin')) === '5.1000');
      await p.click('#back');
      check('window_pass 返回后恢复默认正式', (await p.inputValue('#vin')) === '5.0000' && (await txt(p, '#formal')).includes('V0.7 正式报告'));
      check('window_pass 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== target_a（目标 A；无解） =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'target_a', 'voltreach_report.html'));
      let b = await txt(p, '#formal'), w = await txt(p, '#worstinfo'), v = await txt(p, '#verdictbody');
      check('target_a 默认双开正式报告目标 A', b.includes('目标 A：无可行正电流区间') && b.includes('工程 FAIL') && v.includes('反求目标 负载 A'));
      check('target_a 无解时最先触限标注原因', w.includes('最先触限：无可行区间（约束冲突）') && v.includes('无可行区间'));
      check('target_a 滑块标题为目标 A', (await txt(p, '#sliderlabel')).includes('负载 A 电流（反求目标）'));
      const cons = await p.evaluate(() => uiCons.map(c => ({ tag: c.tag, load: c.load, kind: c.kind })));
      check('target_a 约束标签为 A/B 且编号精确', cons.some(c => c.tag === 'A:max_v' && c.load === 'A') && cons.some(c => c.tag === 'B:min_v' && c.load === 'B') && !cons.some(c => String(c.load).endsWith(':')));
      await shot(p, '10_target_a_双开无解');
      await p.click('[data-mode="0"]'); // 仅A
      b = await txt(p, '#formal'); l = await txt(p, '#loads');
      check('target_a 仅A 正式通过', b.includes('工况 仅A · 通过') && b.includes('可行区间 [0, 1.176471]') && b.includes('当前 0.5 A 在区间内') && b.includes('最先触限 A:min_v') && l.includes('4.9075 V') && l.includes('关断'));
      await setSlider(p, 180);
      b = await txt(p, '#formal'); l = await txt(p, '#loads');
      check('target_a 拖 A 到 1.8A 交互试算欠压', b.includes('交互试算') && l.includes('试算欠压 53 mV') && l.includes('4.7970 V'));
      const ti = await p.evaluate(() => { const t = trialInterval(D, trialSpecFor(D)); return { max: t.max_a, binding: t.binding, reduce: t.reduce_required_a }; });
      check('target_a 试算上限与引擎一致', Math.abs(ti.max - 1.1764705882353) < 1e-9 && ti.binding.join(',') === 'A:min_v' && Math.abs(ti.reduce - (1.8 - 1.1764705882353)) < 1e-6, JSON.stringify(ti));
      await shot(p, '11_target_a_试算1.8A');
      await p.click('#back');
      await p.click('[data-mode="1"]'); // 仅B → 目标 A 关断，B 固定 1.5A 已欠压
      b = await txt(p, '#formal'); l = await txt(p, '#loads');
      check('target_a 仅B 目标 A 关断且无可行开启区间', b.includes('工况 仅B · 未通过') && b.includes('目标 A：无可行正电流区间') && l.includes('负载 A') && l.includes('关断') && l.includes('目标负载当前关断') && l.includes('欠压 8 mV'));
      check('target_a 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== upper_window（上限形成最低电流；源窗区间禁用试算） =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'upper_window', 'voltreach_report.html'));
      let b = await txt(p, '#formal'), v = await txt(p, '#verdictbody'), w = await txt(p, '#worstinfo'), l = await txt(p, '#loads');
      check('upper_window 正式报告与下界', b.includes('可行区间 [0.555556, 1.25]') && b.includes('最先触限 B:min_v') && b.includes('下界由 B:max_v') && b.includes('B 电压上限') && w.includes('下界由 B:max_v'));
      check('upper_window 源端为区间窗，试算禁用', (await p.isDisabled('#slider')) && (await p.isDisabled('#vin')) && (await txt(p, '#trialnote')).includes('源端为区间窗口') && (await txt(p, '#flag')).includes('正式报告'));
      check('upper_window 双开卡片窗口范围与上限余量', l.includes('4.8775–5.1275 V') && l.includes('4.8320–5.0820 V') && l.includes('上限余 22.5 mV') && l.includes('上限余 68 mV'));
      check('upper_window 约束 load 字段精确可定位', await p.evaluate(() => uiCons.filter(c => c.tag.endsWith(':max_v')).every(c => c.load === c.tag.slice(0, -6) && ['A', 'B'].includes(c.load))));
      await shot(p, '12_upper_window_双开');
      await p.click('[data-mode="0"]'); // 仅A
      b = await txt(p, '#formal'); l = await txt(p, '#loads');
      check('upper_window 仅A 的 A 过压 7.5 mV 且目标 B 下限约束', b.includes('工况 仅A · 未通过') && b.includes('可行区间 [0.555556, 1.25]') && l.includes('4.9075–5.1575 V') && l.includes('过压 7.5 mV') && l.includes('关断'));
      const idx = await p.evaluate(() => uiCons.findIndex(c => c.tag === 'B:max_v'));
      await p.evaluate(i => document.querySelector('#verdictbody tr[data-con="' + i + '"]').click(), idx);
      check('upper_window 点击 B:max_v 定位负载 B', (await p.evaluate(() => focus)) === 'B' && (await txt(p, '#notice')).includes('负载 B 端电压约束'));
      await shot(p, '13_upper_window_仅A过压');
      check('upper_window 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== source_cap / edge_cap（当前载流违规） =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'source_cap', 'voltreach_report.html'));
      const b = await txt(p, '#formal'), v = await txt(p, '#verdictbody');
      check('source_cap 工程 FAIL 且违规 3 项', b.includes('工程 FAIL') && b.includes('工况 双开 · 未通过') && b.includes('当前电流上限违规 3 项') && b.includes('无可行正电流区间'));
      check('source_cap 当前工况源上限违规明细', v.includes('当前工况已知电流上限核对') && v.includes('源总电流 2 A / 上限 0.4 A') && v.includes('超限 1.6 A') && v.includes('违规 1 项'));
      check('source_cap 含已知上限禁用试算', (await p.isDisabled('#slider')) && (await p.isDisabled('#vin')) && (await txt(p, '#trialnote')).includes('含已知电流上限'));
      check('source_cap 约束 source 不可定位铜段解释', (await txt(p, '#worstinfo')).includes('无可行区间') && await p.evaluate(() => uiCons.some(c => c.tag === 'source' && c.kind === 'source_current_limit' && c.load == null)));
      const scIdx = await p.evaluate(() => uiCons.findIndex(c => c.tag === 'source'));
      await p.evaluate(i => document.querySelector('#verdictbody tr[data-con="' + i + '"]').click(), scIdx);
      check('source_cap 点击源约束解释无单段铜线', (await txt(p, '#notice')).includes('不对应单段铜线'));
      await shot(p, '14_source_cap_违规');
      await p.click('[data-mode="0"]'); // 仅A：A 电压过但源 0.5>0.4 违规
      const b0 = await txt(p, '#formal'), v0 = await txt(p, '#verdictbody'), l0 = await txt(p, '#loads');
      check('source_cap 仅A 电压过但工况 FAIL', b0.includes('工况 仅A · 未通过') && v0.includes('源总电流 0.5 A / 上限 0.4 A') && v0.includes('超限 0.1 A') && l0.includes('余量'));
      check('source_cap 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'edge_cap', 'voltreach_report.html'));
      const b = await txt(p, '#formal'), v = await txt(p, '#verdictbody');
      check('edge_cap 边 NE0001 上限纳入交集', b.includes('工况 双开 · 未通过') && b.includes('可行区间 [0, 0.7]') && b.includes('最先触限 edge:NE0001') && b.includes('当前电流上限违规 2 项'));
      check('edge_cap 边违规明细含图元', v.includes('边 NE0001（图元 653ac4c0904ed1ae，回流）电流 2 A / 上限 1.2 A') && v.includes('超限 0.8 A'));
      const idx = await p.evaluate(() => uiCons.findIndex(c => c.tag === 'edge:NE0001'));
      await p.evaluate(i => document.querySelector('#verdictbody tr[data-con="' + i + '"]').click(), idx);
      check('edge_cap 点击边约束按物理图元定位', (await txt(p, '#notice')).includes('已按约束 edge:NE0001 定位边 NE0001（图元 653ac4c0904ed1ae，底层）') && (await txt(p, '#eid')) === 'NE0001' && (await txt(p, '#identity')).includes('图元 653ac4c0904ed1ae'));
      await shot(p, '15_edge_cap_边定位');
      check('edge_cap 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== multi_id（任意负载 ID / 工况名 / 目标） =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'multi_id', 'voltreach_report.html'));
      const b = await txt(p, '#formal'), l = await txt(p, '#loads'), w = await txt(p, '#worstinfo'), modes = await txt(p, '#modes');
      check('multi_id 负载/工况/目标全部来自数据', b.includes('工况 C_双开 · 未通过') && b.includes('目标 COLD：') && b.includes('COLD:min_v（负载 COLD 电压下限）') && modes.includes('C_仅A') && modes.includes('C_仅B') && modes.includes('C_双开'));
      check('multi_id 卡片与压降侧', l.includes('负载 HOT') && l.includes('负载 COLD') && l.includes('4.8775 V') && l.includes('4.8320 V') && w.includes('最先触限：COLD:min_v') && w.includes('COLD 支路'));
      check('multi_id 滑块为目标 COLD', (await txt(p, '#sliderlabel')).includes('负载 COLD 电流（反求目标）'));
      const cons = await p.evaluate(() => uiCons.map(c => ({ tag: c.tag, load: c.load })));
      check('multi_id 多字符负载编号精确', cons.some(c => c.tag === 'COLD:max_v' && c.load === 'COLD') && cons.some(c => c.tag === 'HOT:min_v' && c.load === 'HOT') && !cons.some(c => String(c.load).endsWith(':')));
      await shot(p, '16_multi_id');
      check('multi_id 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== via_partial（未知过孔 → UNDETERMINED，未知灰显） =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'via_partial', 'voltreach_report.html'));
      const b = await txt(p, '#formal'), l = await txt(p, '#loads'), v = await txt(p, '#verdictbody'), w = await txt(p, '#worstinfo');
      check('via_partial 未完成判定保留原因', b.includes('V0.6 未完成判定') && b.includes('UNDETERMINED') && b.includes('main_analysis_partial') && b.includes('含过孔：孔壁电阻未知') && (await txt(p, '#flag')).includes('未定'));
      check('via_partial 试算禁用', (await p.isDisabled('#slider')) && (await p.isDisabled('#vin')) && (await txt(p, '#trialnote')).includes('未完成判定'));
      check('via_partial 已知负载 A 仅局部值、B 未核算不按 0', l.includes('72.5 mV') && l.includes('V0.5 环路压降（未判定）') && l.includes('未核算') && !l.includes('PASS') && !l.includes('欠压') && !l.includes('0.0000 V'));
      await p.evaluate(() => { document.getElementById('extra').open = true; });
      check('via_partial 未知项灰显与计数', (await p.locator('#rows tr.unk').count()) === 1 && (await txt(p, '#rows tr.unk')).includes('via_t1') && (await p.locator('#board [data-unknown-mark]').count()) >= 1 && w.includes('未核算 1 项（灰显，不按 0 计）'));
      check('via_partial 未核算原因在正式明细', v.includes('未核算分支/段') && v.includes('via_barrel_resistance_unknown'));
      await p.evaluate(() => { document.getElementById('extra').open = true; });
      await shot(p, '17_via_partial');
      // 局部工况切换仍不出现合格结论
      await p.click('[data-mode="0"]');
      const l0 = await txt(p, '#loads'), b0 = await txt(p, '#formal');
      check('via_partial 仅A 局部 A 42.5 mV 且仍无正式判定', b0.includes('未完成判定') && l0.includes('42.5 mV') && !l0.includes('PASS') && !l0.includes('欠压'));
      check('via_partial 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== v042_partial（V0.4.2 归档 partial） =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'v042_partial', 'voltreach_report.html'));
      const b = await txt(p, '#formal'), l = await txt(p, '#loads'), v = await txt(p, '#verdictbody');
      check('v042 未完成判定不冒充正式结论', b.includes('UNDETERMINED') && b.includes('main_analysis_partial') && !b.includes('V0.7 正式报告') && (await txt(p, '#trialnote')).includes('未完成判定'));
      check('v042 局部环路压降保留且不判 PASS/FAIL', l.includes('139.19 mV') && l.includes('143.52 mV') && l.includes('V0.5 环路压降（未判定）') && !l.includes('PASS') && !l.includes('FAIL') && !l.includes('欠压') && !l.includes('余量'));
      check('v042 明细保留局部环路与原因', v.includes('139.1867') && v.includes('143.52') && v.includes('copper_resistance_mOhm') && v.includes('以上为 V0.5 已算出') && v.includes('完整（V0.5 局部）'));
      check('v042 试算与滑块禁用', (await p.isDisabled('#slider')) && (await p.isDisabled('#vin')));
      await shot(p, '18_v042_partial');
      await p.click('[data-mode="0"]');
      const l0 = await txt(p, '#loads');
      check('v042 切换工况后局部值更新且不残留', l0.includes('V0.5 环路压降（未判定）') && !l0.includes('143.52 mV') && !l0.includes('PASS'));
      check('v042 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== endpoint_swap / primitive_change =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'endpoint_swap', 'voltreach_report.html'));
      const b = await txt(p, '#formal'), l = await txt(p, '#loads'), info = await txt(p, '#info');
      check('endpoint_swap 端点随配置更新', info.includes('A J3.2/J3.1') && info.includes('B J2.2/J2.1') && info.includes('源 J1.2（正）/J1.1（负）'));
      check('endpoint_swap 结果按新端点重算', b.includes('可行区间 [0, 1.058824]') && b.includes('至少降低 0.441176 A') && l.includes('4.8840 V') && l.includes('4.8125 V') && l.includes('欠压 37.5 mV'));
      await shot(p, '19_endpoint_swap');
      check('endpoint_swap 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'primitive_change', 'voltreach_report.html'));
      await p.evaluate(() => { document.getElementById('extra').open = true; });
      const idx = await p.evaluate(() => D.edges.findIndex(e => e.id === 'PE0001'));
      await p.click(`tr[data-i="${idx}"] button`);
      const ident = await txt(p, '#identity');
      check('primitive_change 图元 ID 来自新快照', ident.includes('图元 feedfacecafebeef') && !ident.includes('93e1f086bcf1e3ba') && (await txt(p, '#eid')) === 'PE0001');
      const rawHasNew = await p.evaluate(() => JSON.stringify(REPORT).includes('feedfacecafebeef') && !JSON.stringify(REPORT).includes('93e1f086bcf1e3ba'));
      check('primitive_change 报告数据无旧图元 ID', rawHasNew);
      await shot(p, '20_primitive_change');
      check('primitive_change 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== v05_only（无 spec） =====================
    {
      const { page: p, errors } = await open(browser, path.join(ROOT, 'v05_only', 'voltreach_report.html'));
      const b = await txt(p, '#formal'), l = await txt(p, '#loads');
      await p.evaluate(() => { document.getElementById('bindingcard').open = true; });
      const bind = await txt(p, '#bindingbody');
      check('v05_only 仅显示 V0.5 局部不判电压', b.includes('仅 V0.5 几何/损耗') && b.includes('未做电压合格判定') && !b.includes('正式报告') && l.includes('72.5 mV') && l.includes('118 mV') && l.includes('V0.5 环路压降（未判定）') && !l.includes('PASS') && !l.includes('欠压'));
      check('v05_only 试算禁用与绑定未提供规格', (await p.isDisabled('#slider')) && (await txt(p, '#trialnote')).includes('未提供 V0.6 规格') && bind.includes('电压规格 未提供'));
      await shot(p, '21_v05_only');
      check('v05_only 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }

    // ===================== 移动宽度 =====================
    {
      const { page: p, errors } = await open(browser, cbFile, { viewport: { width: 390, height: 844 } });
      const sw = await p.evaluate(() => document.documentElement.scrollWidth);
      check('mobile 390 无横向溢出', sw <= 390, sw);
      await shot(p, '22_case_b_mobile390');
      check('mobile 无脚本错误', errors.length === 0, errors.join('; '));
      await p.close();
    }
  } finally { await browser.close(); }
  console.log(`\nTOTAL PASS ${pass} FAIL ${fail}`);
  if (fail) { console.log('FAILURES:\n' + failures.join('\n')); process.exit(1); }
})().catch(e => { console.error(e); process.exit(1); });
