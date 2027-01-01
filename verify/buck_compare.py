"""Standalone comparison sheet. HTML works offline except datasheet links."""
from html import escape as esc

STYLE = """
*{box-sizing:border-box}body{background:#eef3f5;color:#162f40;font:15px/1.65 system-ui;margin:auto;padding:28px;max-width:1280px}
header{background:#10384a;color:white;border-radius:18px;padding:26px}header b{color:#80e4d0;letter-spacing:2px}
h1{font-size:clamp(22px,4vw,36px);margin:12px 0}h2{font-size:19px;margin:0 0 8px}p{margin:8px 0}
article,section,details{background:white;border-radius:14px;padding:18px;margin:14px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,255px),1fr));gap:12px}
article{margin:0;border:2px solid transparent}article.pick{border-color:#087c72}article.skip{background:#f9fbfc}
small,a{color:#426376}a{color:#066c69}strong{color:#056b5e}em{color:#ac460d;font-style:normal;font-weight:600}
dl{display:grid;grid-template-columns:auto auto;gap:6px}dd{margin:0;text-align:right;font-variant-numeric:tabular-nums;font-weight:600}
button,select{cursor:pointer;border:1px solid #c8d7dd;background:white;border-radius:8px;padding:8px;font:inherit;color:#153c4b}
button[aria-pressed=true]{background:#10675f;color:white}nav{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:14px 0}
summary{cursor:pointer;font-weight:bold}.calc{background:#edf8f6;border-radius:10px;padding:10px}code{overflow-wrap:anywhere}
@media(max-width:600px){body{padding:12px}header{padding:16px}}@media print{nav{display:none}article{break-inside:avoid}}
"""


def card(c, report):
    m = esc(c['model'])
    selected = m == report['selected']
    flags = 'pick' if selected else ''
    def source(k):
        n = c['pages'][k]
        return f'<a href="{esc(c["url"])}#page={n}" target="_blank" rel="noopener">p.{n}</a>'
    lo, hi = c['vin_v']
    state = '<strong>可继续校核</strong>' if not c['reasons'] else '<em>排除</em>'
    if c['reasons']:
        flags += ' skip'
    html = f"""<article class="{flags}" data-model="{m}">
    {state} {' · 已指定' if selected else ''}<h2>{m}</h2>
    <small>{esc(c['doc'])}</small><dl>
    <dt>输入 {source('vin_v')}</dt><dd>{lo:g}–{hi:g} V</dd>
    <dt>额定 {source('max_a')}</dt><dd>{c['max_a']:g} A</dd>
    <dt>额定减负载</dt><dd>{c['margin_a']:+.4g} A</dd>
    <dt>反馈 {source('fb_v')}</dt><dd>{c['fb_v']:g} V</dd>
    <dt>开关 {source('khz')}</dt><dd>{c['khz']} kHz</dd></dl>
    <small>FB · {esc(c['fb_condition'])}<br>{esc(c['frequency'])}</small>"""
    if c['reasons']:
        html += '<p><em>'+'、'.join(c['reasons'])+'</em></p>'
    else:
        v = c['calc']
        if not c['margin_a']:
            html += '<p><em>已达额定，零电流余量</em></p>'
        html += f"""<dl class="calc"><dt>上阻 / 下阻</dt><dd>{v['top_k']:.5g} / 10 kΩ</dd>
        <dt>电感起点</dt><dd>{v['l_uh']:.5g} µH</dd>
        <dt>目标峰值</dt><dd>{v['peak_a']:.5g} A</dd>
        <dt>输入电容*</dt><dd>{v['cin_uf']:.5g} µF</dd>
        <dt>输出电容*</dt><dd>{v['cout_uf']:.5g} µF</dd>
        <dt>最短导通需求</dt><dd>{v['ton_ns']:.5g} ns</dd></dl>"""
        html += '<strong>有离线草稿模板</strong>' if c['template'] else '参数化原理图 · 未验证 PCB'
    pins = ' · '.join(f'{esc(k.upper())} {esc(n)}' for k,n in c['pins'].items())
    return html + f"<p>{esc(c['notes'])}</p><small>审查引脚 {source('pins')}<br>{pins}</small></article>"


def sheet(r):
    if r['assumptions']['mode']=='fixed_ldo':
        from fixed_ldo import linear_page
        return linear_page(r)
    lo,hi = r['vin_v']
    vin = f'{lo:g}' if lo==hi else f'{lo:g}–{hi:g}'
    rows = sorted(r['rows'], key=lambda c:(c['model']!=r['selected'],bool(c['reasons'])))
    count = sum(not c['reasons'] for c in rows)
    draft = ''
    if 'draft' in r:
        d = r['draft']
        a = d['corner']
        if a['ratio'] is None:
            message = '谷值不再为正，连续导通公式不适用。请核对轻载模式。'
        else:
            action = '超过' if a['ratio']>.30 else '未超过'
            message = (f"估算峰峰纹波 {a['ripple_a']:.3f} A，占负载 {a['ratio']:.1%}，{action} 30% 试算目标。"
                       f"按相同公差反算，标称电感至少 {a['nominal_uh_for_target']:.3f} µH。"
                       "仅作目标比较，换值前须复核芯片允许范围和稳定性。")
        draft = f"""<section><h2>本次草稿输入 · {d['model']}</h2>
        上阻 / 下阻 {d['top_k']:g} / {d['bottom_k']:g} kΩ　标称输出 {d['nominal_v']:.6f} V　
        电感 {d['l_uh']:g} µH　假设有效输入 / 输出电容 {d['cin_uf']:g} / {d['cout_uf']:g} µF
        <p><strong>电感复核</strong>　f 最低 {a['fmin_khz']:g} kHz、L 最低 {a['lmin_uh']:g} µH 时，{message}</p>
        <p>以上为受控模板输入，沿用原有器件约束。卡片中的理想试算不会覆盖模板。出图状态见入口报告。</p></section>"""
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>电之所至 · 降压选型</title><style>{STYLE}</style>
    <header><b>电之所至　 /　 BUCK 选型</b><h1>{vin} V → {r['vout_v']:g} V　·　{r['amps']:g} A</h1>
    {count} / {len(rows)} 款通过基本筛选　·　仅核对直流输入、持续电流及基本降压条件</header>
    {draft}<nav><button aria-pressed="false">只看候选</button>
    <label>聚焦型号　<select><option value="">全部对比</option>{''.join('<option>'+c['model']+'</option>' for c in rows)}</select></label>
    <small>仅切换视图，指定型号请用 --model</small></nav>
    <div class="grid">{''.join(card(c,r) for c in rows)}</div>
    <section><h2>读数边界</h2>* 仅为稳态纹波对应的理想有效容量下限。选型还需核对数据手册最低容量、直流偏压降额、ESR、负载阶跃和环路稳定性。
    额定差值不代表还能增载。请核对输入尖峰、压差、最短导通时间、实际频率范围、电感饱和、限流与温升。页码链接指向资料卡提供的在线手册，按卡片版本核对。</section>
    <details open><summary>复算公式与假设</summary>
    <p>理想连续导通，开关频率 f 取卡片值。D = Vo / Vin，最短导通需求 = Dmin / f。上阻 = 10 kΩ × (Vo / VFB − 1)。</p>
    <p>ΔI = 30% × I，L = Vo × (1 − Dmin) / (f × ΔI)，峰值 = I + ΔI / 2。</p>
    <p>Cin ≥ I × max[D(1 − D)] / (f × 0.4 V)，在输入范围内取最接近 0.5 的占空比。
    Cout ≥ ΔI / (8 × f × 1% × Vo)。均按峰峰值估算。</p></details>
    <script>
    const b=document.querySelector('button'), s=document.querySelector('select');
    function filter(on) {{
      b.setAttribute('aria-pressed',String(on));
      for(const a of document.querySelectorAll('article'))
        a.hidden=on?a.classList.contains('skip'):!!s.value&&a.dataset.model!==s.value;
    }}
    b.onclick=()=>{{s.value='';filter(b.getAttribute('aria-pressed')!=='true')}};
    s.onchange=()=>filter(false);
    </script></html>"""
