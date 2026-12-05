import json, sys, html
from playwright.sync_api import sync_playwright

# 事件驱动扫描 · 竖版暗黑币安风: python3 render_event.py data.json out.png
# iPhone 16 Pro 竖屏: 402pt 宽 @3x = 1206px, 一屏 874pt(内容多时自动加长)
d = json.load(open(sys.argv[1], encoding="utf-8"))
out_png = sys.argv[2]
E = lambda s: html.escape(str(s))
COL = {"red": "red", "grn": "grn", "yel": "yel"}


def cls(x):
    return COL.get(x or "", "")


def lines(x):
    if isinstance(x, list):
        return "<br>".join(E(i) for i in x)
    return "<br>".join(E(i) for i in str(x).split("\n"))


def card(c):
    tag = c.get("tag", "观察")
    tcls = "tg" if tag == "可做" else ("tr" if tag in ("做空", "风险") else "ty")
    st = "".join(f'<div class="st"><div class="l">{E(s["l"])}</div><div class="v num {cls(s.get("c"))}">{E(s["v"])}</div></div>'
                 for s in c.get("stats", [])[:3])
    st = f'<div class="stats">{st}</div>' if st else ""
    sc = ""
    if c.get("bull") or c.get("bear"):
        b, r = c.get("bull") or {}, c.get("bear") or {}
        sc = (f'<div class="sc"><div class="s up"><div class="h"><small>多</small><span class="num grn">{E(b.get("v", ""))}</span></div><p>{lines(b.get("p", ""))}</p></div>'
              f'<div class="s dn"><div class="h"><small>空</small><span class="num red">{E(r.get("v", ""))}</span></div><p>{lines(r.get("p", ""))}</p></div></div>')
    ev = "".join(f'<span>{E(e["l"])} <b class="num {cls(e.get("c"))}">{E(e["v"])}</b></span>' for e in c.get("ev", [])[:2])
    ev = f'<div class="ev">{ev}</div>' if ev else ""
    chips = ""
    for ch in c.get("chips", [])[:4]:
        if isinstance(ch, dict):
            chips += f'<span class="chip">{E(ch.get("t", ""))} <b class="num">{E(ch.get("v", ""))}</b></span>'
        else:
            chips += f'<span class="chip">{E(ch)}</span>'
    chips = f'<div class="chips">{chips}</div>' if chips else ""
    return (f'<div class="card"><div class="ch"><div class="tk"><b>{E(c["ticker"])}</b><span>{E(c.get("title", ""))}</span></div>'
            f'<span class="tag {tcls}">{E(tag)}</span></div>'
            f'<div class="time"><span class="num">{E(c.get("time", ""))}</span><span>{E(c.get("time_label", ""))}</span><i>{E(c.get("status", "未发生"))}</i></div>'
            f'{st}{sc}{ev}{chips}</div>')


cards = d.get("cards", [])[:2]
body_cards = "".join(card(c) for c in cards) if cards else \
    f'<div class="card none"><div class="nt">今日无值得做的事件驱动机会</div><p>{lines(d.get("none_reason", ""))}</p></div>'
n_do = sum(1 for c in cards if c.get("tag") in ("可做", "做空"))
n_watch = len(cards) - n_do
parts = []
if n_do:
    parts.append(f"<em>{n_do}</em> 条可做")
if n_watch:
    parts.append(f"<em>{n_watch}</em> 条观察")
summ = " · ".join(parts) if parts else "今日无机会"
macro = "".join(f'<div class="mc"><div class="n">{E(m["n"])}</div><div><div class="d"><span class="num">{E(m["d"])}</span></div><div class="x">{E(m.get("x", ""))}</div></div></div>'
                for m in d.get("macro", [])[:4])
macro = f'<div class="sec">宏观</div><div class="macro">{macro}</div>' if macro else ""
nxt = d.get("next", [])[:4]
tl = "".join(f'<div class="tp"><div class="dot"></div><div class="num">{E(n["d"])}</div><div>{lines(n["t"])}</div></div>' for n in nxt)
tl = f'<div class="sec">下一个关注</div><div class="tl" style="--n:{len(nxt)}">{tl}</div>' if tl else ""
mkt = d.get("market", "美股开市")
mcls = "open" if "开" in mkt else "open closed"

CSS = """:root{--bg:#0B0E11;--card:#181A20;--card2:#1E2329;--line:#2B3139;--y:#F0B90B;--g:#0ECB81;--r:#F6465D;--t:#EAECEF;--s:#848E9C;--m:#5E6673}
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:402px;background:var(--bg)}
body{min-height:874px;font-family:"Noto Sans CJK SC","Noto Sans SC",sans-serif;color:var(--t);padding:52px 14px 30px;-webkit-font-smoothing:antialiased}
.num{font-family:"DejaVu Sans","Noto Sans",sans-serif;font-variant-numeric:tabular-nums;letter-spacing:-.2px}
.hd{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
.brand{display:flex;align-items:center;gap:8px}
.logo{width:22px;height:22px;transform:rotate(45deg);background:var(--y);border-radius:4px;position:relative;flex:none}
.logo:after{content:"";position:absolute;inset:6px;background:var(--bg);border-radius:1px}
.brand b{font-size:17px;font-weight:700}
.sub{font-size:12px;color:var(--s);margin-top:1px}.sub em{font-style:normal;color:var(--y);font-weight:700}
.date{font-size:11px;color:var(--s);text-align:right;line-height:1.35}
.date .num{color:var(--t);font-size:13px;font-weight:600}
.open{display:inline-flex;align-items:center;gap:4px;color:var(--g);font-size:10px}
.open:before{content:"";width:6px;height:6px;border-radius:50%;background:var(--g)}
.open.closed{color:var(--r)}.open.closed:before{background:var(--r)}
.card{background:var(--card);border-radius:12px;padding:11px 12px;margin-bottom:8px;border:1px solid #20252c}
.card.none{padding:16px 14px}.card.none .nt{font-size:16px;font-weight:700;color:var(--y);margin-bottom:6px}.card.none p{font-size:12px;color:#B7BDC6;line-height:1.55}
.ch{display:flex;align-items:center;justify-content:space-between;margin-bottom:7px}
.tk{display:flex;align-items:baseline;gap:7px;min-width:0}
.tk b{font-size:18px;font-weight:800;font-family:"DejaVu Sans",sans-serif;letter-spacing:.3px}
.tk span{font-size:11.5px;color:var(--s);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tag{font-size:10.5px;font-weight:700;padding:3px 8px;border-radius:4px;flex:none}
.tg{background:var(--g);color:#0B0E11}.ty{background:var(--y);color:#0B0E11}.tr{background:var(--r);color:#fff}
.time{display:flex;align-items:center;gap:8px;background:var(--card2);border-radius:8px;padding:6px 10px;margin-bottom:6px}
.time .num{color:var(--y);font-weight:700;font-size:15px;white-space:nowrap}
.time span{font-size:12px;color:var(--t)}
.time i{font-style:normal;font-size:10px;color:var(--s);margin-left:auto;border:1px solid var(--line);padding:1px 5px;border-radius:3px;white-space:nowrap}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-bottom:6px}
.st{background:var(--card2);border-radius:8px;padding:6px 8px}
.st .l{font-size:10px;color:var(--s)}
.st .v{font-size:15px;font-weight:700;margin-top:1px;white-space:nowrap}
.red{color:var(--r)}.grn{color:var(--g)}.yel{color:var(--y)}
.sc{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:7px}
.s{border-radius:8px;padding:7px 9px}
.s.up{background:rgba(14,203,129,.08);border-left:3px solid var(--g)}
.s.dn{background:rgba(246,70,93,.08);border-left:3px solid var(--r)}
.s .h{display:flex;justify-content:space-between;align-items:baseline;gap:6px}
.s .h small{font-size:10.5px;color:var(--s)}
.s .h .num{font-size:15px;font-weight:800;white-space:nowrap}
.s p{font-size:11px;color:#B7BDC6;line-height:1.45;margin-top:3px}
.ev{display:flex;align-items:center;justify-content:space-between;border-top:1px dashed var(--line);padding-top:7px;font-size:11.5px;color:var(--s)}
.ev b{color:var(--t);font-weight:700}.ev b.grn{color:var(--g)}.ev b.red{color:var(--r)}.ev b.yel{color:var(--y)}
.chips{display:flex;flex-wrap:wrap;gap:4px;margin-top:7px}
.chip{font-size:10.5px;color:#B7BDC6;background:var(--card2);border:1px solid var(--line);border-radius:4px;padding:2px 6px}
.chip b{color:var(--y);font-weight:600}
.sec{font-size:12px;color:var(--s);font-weight:600;margin:2px 2px 6px;display:flex;align-items:center;gap:6px}
.sec:before{content:"";width:3px;height:11px;background:var(--y);border-radius:2px}
.macro{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px}
.mc{background:var(--card);border:1px solid #20252c;border-radius:10px;padding:7px 11px;display:flex;align-items:center;gap:9px}
.mc .d{font-size:11px;color:var(--s)}.mc .d .num{color:var(--y);font-weight:700}
.mc .n{font-size:15px;font-weight:800;color:var(--t);white-space:nowrap}
.mc .x{font-size:11px;color:#B7BDC6}
.tl{background:var(--card);border:1px solid #20252c;border-radius:10px;padding:9px 10px 8px;display:flex;justify-content:space-between;position:relative}
.tl:before{content:"";position:absolute;left:calc(100% / var(--n) / 2);right:calc(100% / var(--n) / 2);top:15px;height:2px;background:var(--line)}
.tp{flex:1;text-align:center;position:relative}
.dot{width:10px;height:10px;border-radius:50%;background:var(--bg);border:2px solid var(--y);margin:2px auto 6px}
.tp .num{font-size:12.5px;font-weight:700}
.tp div:last-child{font-size:10.5px;color:#B7BDC6;line-height:1.35;margin-top:1px}
.ft{text-align:center;font-size:10px;color:var(--m);margin-top:9px}"""

page = (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>{CSS}</style></head><body>'
        f'<div class="hd"><div class="brand"><div class="logo"></div><div><b>事件驱动扫描</b><div class="sub">{summ}</div></div></div>'
        f'<div class="date"><span class="num">{E(d["date"])}</span> {E(d.get("weekday", ""))}<br><span class="{mcls}">{E(mkt)}</span></div></div>'
        f'{body_cards}{macro}{tl}'
        f'<div class="ft">{E(d.get("footer", "概率均为纯先验，非分布 · 时间均为台北时间"))}</div></body></html>')

with sync_playwright() as p:
    try:
        b = p.chromium.launch()
    except Exception:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    pg = b.new_page(viewport={"width": 402, "height": 874}, device_scale_factor=3)
    pg.set_content(page)
    pg.wait_for_timeout(200)
    pg.screenshot(path=out_png, full_page=True)
    b.close()
print("ok", out_png)
