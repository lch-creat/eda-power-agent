// V0.8 交互报告浏览器验收：V0.8 改板对比区渲染 + 41 号卡片文案修正（继续增流时先触限 / 已达边界 / 电压与电流违规分示）
// 用法：node tests/test_v08_browser.cjs <v08_browser_fixtures 输出目录> <截图目录>
// 依赖 playwright-core（NODE_PATH 指定 node_modules）与无头 Edge/Chrome；离线，不访问网络、不启动 EDA。
'use strict';
const fs = require('fs'), path = require('path'), url = require('url');
let pw = null;
for (const m of ['playwright-core', 'playwright']) { try { pw = require(m); break; } catch (e) {} }
if (!pw) { console.error('需要 playwright-core 或 playwright（NODE_PATH 指定）'); process.exit(2); }
const ROOT = path.resolve(process.argv[2] || '.');
const SHOTS = path.resolve(process.argv[3] || path.join(ROOT, 'shots'));
fs.mkdirSync(SHOTS, { recursive: true });
const EDGE = process.env.EDGE_EXE || (fs.existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
  ? 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
  : 'C:/Program Files/Google/Chrome/Application/chrome.exe');
let pass = 0, fail = 0; const failures = [];
function check(name, cond, detail) {
  if (cond) { pass++; console.log('PASS ' + name); }
  else { fail++; const d = detail === undefined ? '' : ' :: ' + String(detail).slice(0, 600); console.log('FAIL ' + name + d); failures.push(name + d); }
}
const fileUrl = p => url.pathToFileURL(p).href;
const txt = (page, sel) => page.locator(sel).innerText();
async function open(browser, file) {
  const page = await browser.newPage({ viewport: { width: 1366, height: 950 } });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route(/^https?:/, r => r.abort());
  await page.goto(fileUrl(file));
  await page.waitForFunction(() => document.getElementById('formal') && document.getElementById('formal').innerText.trim().length > 0).catch(() => {});
  await page.waitForTimeout(150);
  return { page, errors };
}

(async () => {
  const meta = JSON.parse(fs.readFileSync(path.join(ROOT, 'fixture_meta.json'), 'utf8'));
  const browser = await pw.chromium.launch({ executablePath: EDGE, headless: true, args: ['--disable-background-networking'] });
  try {
    // ---------- A. V0.8 改板对比报告 ----------
    {
      const { page: p, errors } = await open(browser, meta.compare.file);
      check('v08 对比页无脚本错误', errors.length === 0, errors.join('; '));
      check('v08 对比页摘要校验通过', (await p.evaluate(() => REPORT_DIGEST_STATE)) === 'ok');
      check('v08 对比页无加载错误', (await txt(p, '#msg')).trim() === '');
      const hidden = await p.evaluate(() => document.getElementById('w08card').hidden);
      check('v08 改板对比区可见', hidden === false);
      const w = await txt(p, '#w08body');
      check('v08 对比总判定与计划/预检标签', w.includes('对比总判定 通过') && w.includes('计划 PLAN_READY_PREVIEW_ONLY') && w.includes('预检 PRECHECK_PASS（接受 2 / 拒绝 0）'));
      check('v08 关键检查逐项通过', w.includes('仅计划图元改宽') && w.includes('其它图元不变') && w.includes('板框不变') && w.includes('未新增 DRC 违规项') && w.includes('未新增飞线') && w.includes('全部开启工况通过') && w.includes('供电改善'));
      check('v08 改动图元表含两个原始 ID', w.includes('98fadfac86941945') && w.includes('e4c7fd2d298189f4') && w.includes('25') && w.includes('50'));
      check('v08 供电前后对比数值（双开 B 压降/端电压）', w.includes('4.8320 → 4.8560') && w.includes('118 → 94') && w.includes('4.8775 → 4.8775'), w.slice(0, 300));
      check('v08 预检明细（锁定/禁改区/板框/间距）展示', w.includes('空间预检逐项') && w.includes('接受') && w.includes('ACCEPT') === false);
      check('v08 正式判定仍为改后工程 PASS', (await txt(p, '#formal')).includes('V0.7 正式报告') && (await txt(p, '#formal')).includes('工程 PASS'));
      // 41 号文案：改后 B 仍有余量（6 mV）但为绑定约束 → 继续增流时先触限，不是已达边界/电压越限
      let l = await txt(p, '#loads');
      check('v08 有余额绑定负载显示继续增流时先触限', l.includes('继续增流时先触限') && !l.includes('已达边界') && !l.includes('电压越限') && l.includes('电压余量 6 mV'), l.slice(0, 300));
      check('v08 不再出现旧文案 试算触限', !l.includes('试算触限'));
      // 强制把目标电流移动到区间上界：达到边界 → 已达边界
      const moved = await p.evaluate(() => {
        const ti = trialInterval(D, trialSpecFor(D));
        if (!ti || ti.max_a == null) return null;
        curr[D.loads.indexOf(D.target)] = ti.max_a; draw();
        return { max: ti.max_a };
      });
      l = await txt(p, '#loads');
      check('v08 到达边界时显示已达边界', !!moved && l.includes('已达边界') && !l.includes('继续增流时先触限') && l.includes('试算余量 0 mV'), JSON.stringify(moved));
      await p.screenshot({ path: path.join(SHOTS, 'v08_compare_boundary.png'), fullPage: true });
      await p.evaluate(() => { const s = document.getElementById('slider'); s.value = 150; s.dispatchEvent(new Event('input', { bubbles: true })); });
      await p.locator('#w08card').scrollIntoViewIfNeeded();
      await p.screenshot({ path: path.join(SHOTS, 'v08_compare_report.png'), fullPage: true });
    }
    // ---------- B. 电压违规与电流违规分别标示 ----------
    {
      const { page: p, errors } = await open(browser, meta.current_cap.file);
      check('current_cap 无脚本错误', errors.length === 0, errors.join('; '));
      check('current_cap 摘要校验通过', (await p.evaluate(() => REPORT_DIGEST_STATE)) === 'ok');
      const b = await txt(p, '#formal'), l = await txt(p, '#loads');
      check('current_cap 正式横幅含电流违规计数', b.includes('当前电流上限违规 1 项') && b.includes('工程 FAIL'));
      check('current_cap 卡片电压状态单独标示', l.includes('电压余量 27.5 mV') && l.includes('电压欠压 18 mV') && l.includes('电压越限'));
      check('current_cap 卡片电流违规单独芯片', l.includes('电流违规：源总电流超限 0.1 A'));
      check('current_cap 试算因已知电流上限禁用', await p.evaluate(() => document.getElementById('slider').disabled === true));
      await p.screenshot({ path: path.join(SHOTS, 'v08_current_cap.png'), fullPage: true });
    }
  } finally {
    await browser.close();
  }
  console.log(`TOTAL PASS ${pass} FAIL ${fail}`);
  if (fail) { console.log('FAILURES:\n' + failures.join('\n')); process.exit(1); }
})();
