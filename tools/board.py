# -*- coding: utf-8 -*-
"""机会总榜(晨报合成 E 段): 头部 → 总榜(先形态、后支撑位, 组内按盈亏比) → 形态卡片(每只带图) → 事件驱动 → 分红套利 → 口径
python3 board.py --out 总图.png --pat <目录: patterns.json + charts/> --bars bars.json --scan scan.md
                 [--event event.png] [--event-text event.txt] [--div dividend.md] [--note "额外一行"] [--alerts <alert.py 输出目录>]
任何一段缺失都自动跳过或改用文字; 宽 1206px(iPhone 竖屏 402pt @3x)"""
import argparse, html, json, os, re
from datetime import datetime, timedelta, timezone, date
from PIL import Image
from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True)
for k in ("pat", "bars", "scan", "base-text", "event", "event-text", "div", "note", "alerts", "plan"):
    ap.add_argument("--" + k, default="")
a = ap.parse_args()
E = html.escape
TZ = timezone(timedelta(hours=8))
NOW = datetime.now(TZ)
BG = (11, 14, 17)
NEWB = '<span class="st new">NEW</span>'


def fp(v):
    """点位显示: ≥100万 用「万」取整; 10万~100万 用「万」保留 1 位小数; ≥50 取整(千分位); <50 最多 1 位小数, .0 不显示"""
    v = float(v)
    if abs(v) >= 1e6:
        return f"{round(v / 1e4):,}万"
    if abs(v) >= 1e5:
        return f"{v / 1e4:.1f}".rstrip("0").rstrip(".") + "万"
    if abs(v) >= 50:
        return f"{v:,.0f}"
    return f"{v:.1f}".rstrip("0").rstrip(".")


def readf(p):
    return open(p, encoding="utf-8").read().strip() if p and os.path.exists(p) else ""


def pct(x):
    return f"{x:+.1f}%".replace("-", "−")


def trim(src, dst):
    im = Image.open(src).convert("RGB")
    if im.size[0] != 1206:
        im = im.resize((1206, round(im.size[1] * 1206 / im.size[0])), Image.LANCZOS)
    px = im.load(); w, h = im.size
    blank = lambda y: all(sum(abs(c - b) for c, b in zip(px[x, y], BG)) < 12 for x in range(0, w, 6))
    top = 0
    while top < h - 1 and blank(top):
        top += 1
    bot = h - 1
    while bot > top and blank(bot):
        bot -= 1
    im.crop((0, max(0, top - 30), w, min(h, bot + 31))).save(dst)


def md_block(title, text):
    clean = lambda s: re.sub(r"\*\*(.+?)\*\*", r"\1", re.sub(r"`([^`]*)`", r"\1", s)).strip()
    out, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if ln.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")]); i += 1
            rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c or "--") for c in r)]
            if rows:
                for r in rows[1:]:
                    kv = "".join(f'<div class="kv"><label>{E(clean(h))}</label><span>{E(clean(v))}</span></div>'
                                 for h, v in zip(rows[0][1:], r[1:]) if clean(v))
                    out.append(f'<div class="mrow"><div class="mrt">{E(clean(r[0]))}</div><div class="kvs">{kv}</div></div>')
            continue
        s = clean(re.sub(r"^(#+\s*|>\s*|[-*]\s+)", "", ln))
        if s and s != "---":
            out.append(f"<p>{E(s)}</p>")
        i += 1
    return f'<div class="sec">{E(title)}</div><div class="mcard">{"".join(out)}</div>'



PLAN_CSS = """.pl{--ac:#f0b90b}.pl h4{font-size:30px;font-weight:800;color:#f0b90b;margin:26px 0 10px}.pl h4:first-child{margin-top:4px}
.pl li{font-size:27px;line-height:1.55;color:#c4c9d0;list-style:none;padding-left:26px;position:relative}
.pl li::before{content:"";position:absolute;left:4px;top:17px;width:9px;height:9px;border-radius:50%;background:#5e6673}
.pl p{font-size:27px;line-height:1.55;color:#c4c9d0}.pl b{color:#eaecef}.pl .cg{color:#0ecb81;font-weight:700}.pl .cr{color:#f6465d;font-weight:700}.pl .cy{color:#f0b90b;font-weight:700}
.pt{width:100%;border-collapse:collapse;margin:6px 0 4px;font-size:26px}.pt td{padding:9px 8px;border-bottom:2px solid #22262d;color:#c4c9d0;line-height:1.45;vertical-align:top}
.pt td:first-child{font-weight:800;color:#eaecef;white-space:nowrap;padding-right:26px;width:1%}.pt tr:last-child td{border-bottom:none}
.pt.t2 td:first-child{color:#f0b90b}.pl .ft{margin-top:22px;font-size:23px;color:#5e6673;line-height:1.6}"""
PLAN_KW = {"首选": "cg", "可做": "cg", "正常": "cg", "不追": "cr", "放弃": "cr", "不做": "cr", "试错": "cy", "挂单": "cy", "观察": "cy"}


def plan_block(text):
    """当日操作计划: ## 小标题 / - 列表 / 表格(首行表头不显示) / 注：开头 = 灰色脚注 / **加粗**; 单元格以关键词开头时自动上色"""
    def il(s):
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", E(s.strip()))
        return s.replace("**", "")

    def cell(s):
        h = il(s)
        for k, c in PLAN_KW.items():
            if s.strip().startswith(k):
                return f'<span class="{c}">{k}</span>' + h[len(E(k)):]
        return h
    out, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        ln = lines[i].strip()
        if ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")]); i += 1
            rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c or "--") for c in r)][1:]
            if rows:
                n = max(len(r) for r in rows)
                tr = "".join("<tr>" + "".join(f"<td>{cell(c) if j else il(c)}</td>" for j, c in enumerate(r + [""] * (n - len(r)))) + "</tr>" for r in rows)
                out.append(f'<table class="pt{" t2" if n == 2 else ""}">{tr}</table>')
            continue
        if ln.startswith("##"):
            out.append(f"<h4>{il(ln.lstrip('#'))}</h4>")
        elif ln.startswith(("- ", "* ")):
            out.append(f"<li>{il(ln[2:])}</li>")
        elif ln.startswith("注："):
            out.append(f'<div class="ft">{il(ln[2:])}</div>')
        elif ln and ln != "---":
            out.append(f"<p>{il(ln)}</p>")
        i += 1
    return ('<div class="hr"></div><div class="sec">当日操作计划 <small>据当日总榜与事件 · 非投资建议</small></div>'
            f'<div class="card pl">{"".join(out)}</div>')

# ---------- 数据 ----------
pat = {}
if a.pat and os.path.exists(os.path.join(a.pat, "patterns.json")):
    pat = json.load(open(os.path.join(a.pat, "patterns.json"), encoding="utf-8"))
items = pat.get("items", [])
items = sorted(items, key=lambda x: (x["px"] - x["stop"]) / x["px"])  # 形态组: 按现价距止损, 近的在前(支撑位组仍按盈亏比)
meta = pat.get("meta", {})
bars = json.load(open(a.bars, encoding="utf-8"))["items"] if a.bars and os.path.exists(a.bars) else {}
name2sym = {v.get("name", s): s for s, v in bars.items()}
code = lambda s: s.split(".")[0].replace("-USD", "")

SUP, scan_msg = [], ""
st = readf(a.scan)
for ln in st.splitlines():
    if ln.startswith("|") and re.match(r"\|\s*\d", ln):
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        idx, name, px, sup, basis, dist, entry, stop, tgt, rr = c
        m = re.match(r"([\d,.]+)\s*\((.+)\)", tgt)
        nm = re.sub(r"[🆕👀*\s]", "", name); sym = name2sym.get(nm, nm)
        SUP.append(dict(new="🆕" in name, watch="👀" in name, name=nm, sym=sym, px=float(px.replace(",", "")),
                        sup=float(sup.replace(",", "")), basis=basis.replace("量级关口·", ""), entry=float(entry.replace(",", "")),
                        stop=float(stop.split()[0].replace(",", "")), t=float(m.group(1).replace(",", "")) if m else None,
                        ts=m.group(2) if m else "", rr=float(rr.strip("*R"))))
if not SUP:
    scan_msg = next((ln.strip("⚠️ ").strip() for ln in st.splitlines() if "数据已" in ln or "今日无" in ln), "") or readf(a.base_text)
SUP.sort(key=lambda x: -x["rr"])
# 两组都有的: 只在形态组显示一次, 加注支撑位依据
dup = {}
for x in SUP:
    if any(it["sym"] == x["sym"] for it in items):
        dup[x["sym"]] = x
# 形态警报(alert.py 输出): 没有文件或没有警报时整张图和以前完全一样
AL = []
if a.alerts and os.path.exists(os.path.join(a.alerts, "alerts.json")):
    try:
        AL = json.load(open(os.path.join(a.alerts, "alerts.json"), encoding="utf-8")).get("items", [])
    except Exception:
        AL = []


def earn_txt(e, est=False, short=False):
    if not e:
        return "—" if short else "无财报"
    d = date.fromisoformat(e); n = (d - NOW.date()).days
    if short:
        return f'<span class="warn">{d:%m-%d}⚠</span>' if n <= 14 else f"{d:%m-%d}"
    s = "（预估）" if est else ""
    if n <= 14:
        return f'<span class="warn">⚠ 财报 {d:%m-%d}</span>{s} · {n} 天后，持有到目标2 前要决定是否跨财报'
    return f"财报 <b>{d:%m-%d}</b>{s} · " + (f"距今约 {round(n / 30)} 个月" if n >= 45 else f"{n} 天后")


def st_badge(status, note):
    cls = {"可进场": "go", "扫止损收回": "sw", "等回踩": "obs"}.get(status, "obs")
    note = (note or "").replace("还差 ", "")
    return f'<span class="st {cls}">{"⚡ " if status == "扫止损收回" else ""}{E(status)}{(" " + E(note)) if note else ""}</span>'


TS_MAX = 4.0  # 贴损率(现价距止损 %)不超过这个值才在总榜形态行显示


def rr_badge(it):
    d = round((it["px"] - it["stop"]) / it["px"] * 100, 1)
    rr = f'<span class="rr">{it["rr"]:.1f}R</span>'
    return f'<span class="rg"><span class="ts">贴损 {d:.1f}%</span>{rr}</span>' if d <= TS_MAX else rr


def sup_status(x):
    g = x["entry"] / x["px"] - 1
    return ("可进场", "") if g >= -0.03 else ("等回踩", f"还差 {g * 100:.1f}%".replace("-", "−"))


# ---------- HTML ----------
CSS = """*{box-sizing:border-box;margin:0;padding:0}
body{width:1206px;background:#0b0e11;color:#eaecef;font-family:"Inter","Noto Sans CJK SC",sans-serif;-webkit-font-smoothing:antialiased}
.wrap{padding:44px 48px 8px}.kicker{color:#848e9c;font-size:34px;letter-spacing:8px;font-weight:600}
.date{font-size:76px;font-weight:800;letter-spacing:-1px;margin-top:6px}.sub{font-size:38px;color:#b7bdc6;margin-top:22px}.sub b{color:#f0b90b}
.legend{display:flex;gap:30px;margin-top:18px;font-size:30px;color:#b7bdc6;flex-wrap:wrap}.legend span::before{content:"●";margin-right:10px}
.l1::before{color:#0ecb81}.l2::before{color:#f0b90b}.l3::before{color:#848e9c}.l4::before{color:#3d8bfd}
.hr{height:3px;background:#2a3038;margin:34px 0 30px}
.sec{display:flex;align-items:center;gap:14px;font-size:34px;font-weight:700;color:#d0d4da;margin:8px 0 22px}
.sec::before{content:"";width:14px;height:14px;border-radius:50%;background:#f0b90b}.sec small{font-size:26px;color:#848e9c;font-weight:500}
.rank{background:#181a20;border:2px solid #23272f;border-radius:30px;padding:10px 30px}.row{padding:20px 0;border-bottom:2px solid #22262d}
.grp{display:flex;align-items:center;gap:16px;padding:24px 0 6px}.grp+.row{padding-top:14px}.row+.grp{border-top:3px solid #2f353e;padding-top:30px}
.gt{font-size:30px;font-weight:800;padding:6px 18px;border-radius:12px}.g-p{background:#1d2a44;color:#7fb0ff}.g-s{background:#2b2a1d;color:#d8c27a}
.gn{font-size:26px;color:#848e9c}.row:last-child{border-bottom:none}.row:has(+ .grp){border-bottom:none}
.r1{display:flex;align-items:center;gap:16px;flex-wrap:wrap}.no{color:#5e6673;font-size:30px;font-weight:700;width:46px}.tk{font-size:38px;font-weight:800}
.src{font-size:24px;padding:4px 14px;border-radius:10px;font-weight:600}.s-p{background:#1d2a44;color:#7fb0ff}.s-s{background:#2b2a1d;color:#d8c27a}
.st{font-size:24px;padding:4px 14px;border-radius:10px;font-weight:700}.go{background:#0f3b2b;color:#2ee59d}.obs{background:#2b3139;color:#b7bdc6}
.new{background:#3a3110;color:#f0b90b}.sw{background:#3a3110;color:#f0b90b;border:2px solid #f0b90b}
.rr{margin-left:auto;background:#3a3110;color:#f0b90b;font-weight:800;font-size:32px;padding:6px 18px;border-radius:14px}
.rg{margin-left:auto;display:flex;align-items:center;gap:16px}.rg .rr{margin-left:0}.ts{background:#2b3139;color:#b7bdc6;font-weight:700;font-size:26px;padding:6px 14px;border-radius:12px}
.r2{font-size:26px;color:#848e9c;margin:10px 0 0 62px;line-height:1.45}.r2 b{color:#eaecef;font-weight:700}.warn{color:#f6465d;font-weight:700}
.miss{font-size:24px;color:#5e6673;line-height:1.6;padding:18px 4px 6px}.miss b{color:#848e9c}.empty{font-size:26px;color:#848e9c;padding:14px 0 18px 62px}
.card{background:#181a20;border:2px solid #23272f;border-radius:30px;padding:30px 30px 34px;margin-bottom:30px;position:relative;overflow:hidden}
.card::before{content:"";position:absolute;left:0;top:30px;bottom:30px;width:8px;border-radius:0 6px 6px 0;background:var(--ac)}
.h{display:flex;align-items:center;gap:16px}.h .no{font-size:32px}.h .tk{font-size:44px}.h .nm{font-size:28px;color:#848e9c}
.swb{margin-top:20px;background:rgba(240,185,11,.12);border:2px solid #f0b90b;border-radius:18px;padding:14px 22px}
.swb .t{color:#f0b90b;font-weight:800;font-size:30px}.swb .l{color:#e6d29a;font-size:27px;line-height:1.6;margin-top:4px}.swb b{color:#fff}
.px{display:flex;align-items:flex-end;justify-content:space-between;margin-top:22px}.px .lab{font-size:26px;color:#848e9c}
.px .v{font-size:62px;font-weight:800;letter-spacing:-1px;line-height:1.1}.px .v small{font-size:30px;font-weight:700;color:#0ecb81;margin-left:12px}
.px .v small.dn{color:#f6465d}.px .rt{text-align:right;font-size:26px;color:#b7bdc6;line-height:1.5}.px .rt b{color:#eaecef}
.tags{display:flex;gap:12px;flex-wrap:wrap;margin-top:18px}.tags span{font-size:26px;color:#d8c27a;border:2px solid #4a4220;border-radius:30px;padding:4px 18px}
.lv{display:grid;grid-template-columns:repeat(4,1fr);margin-top:24px;border-top:2px solid #262a31;padding-top:20px}
.lv div{font-size:24px;color:#848e9c;line-height:1.35}.lv div b{display:block;font-size:31px;color:#eaecef;font-weight:800}
.lv .ok b{color:#0ecb81}.lv .tg b{color:#f0b90b}.lv .sl b{color:#f6465d}.lv div i{font-style:normal;font-size:22px;color:#5e6673}
.earn{margin-top:18px;font-size:26px;color:#b7bdc6;background:#1f232b;border-radius:14px;padding:12px 18px}.earn b{color:#eaecef}
.chart{margin-top:22px;border-radius:18px;overflow:hidden;border:2px solid #23272f}.chart img{display:block;width:100%}
.sum{margin-top:20px;font-size:28px;line-height:1.6;color:#c4c9d0}.sum b{color:#f0b90b;font-weight:700}
.ev img{display:block;width:1206px;margin-left:-48px}
.mcard{background:#181A20;border:2px solid #20252c;border-radius:30px;padding:26px 32px;margin-bottom:30px}
.mcard p{font-size:32px;color:#B7BDC6;line-height:1.6}.mcard p+p{margin-top:6px}
.mrow{background:#1E2329;border-radius:20px;padding:18px 24px;margin:14px 0}.mrt{font-size:34px;font-weight:700;color:#F0B90B;margin-bottom:6px}
.kvs{display:grid;grid-template-columns:1fr 1fr;gap:4px 26px}.kv{font-size:28px;color:#EAECEF;line-height:1.45}.kv label{color:#848E9C;margin-right:10px}
.foot{font-size:24px;line-height:1.7;color:#5e6673;padding:10px 0 40px}.foot b{color:#848e9c}"""
CSS_AL = """.l5::before{color:#f6465d}.sub b.rd{color:#f6465d}
.g-a{background:#3a1820;color:#ff6b81}.s-a{background:#3a1820;color:#ff8a9a}.s-u{background:#0f3b2b;color:#2ee59d}
.no.a{color:#f6465d}.rr.rd{background:#3a1820;color:#f6465d}.rr.gn{background:#0f3b2b;color:#0ecb81}
.st.dn{background:#3a1820;color:#ff6b81}.st.up{background:#0f3b2b;color:#2ee59d}.st.ent{background:#3a3110;color:#f0b90b}
.st.brk{background:#f6465d;color:#fff}.st.upb{background:#0ecb81;color:#0b0e11}
.st.ok2{background:#5a1d27;color:#fff;border:2px solid #f6465d}.st.ok3{background:#0f3b2b;color:#fff;border:2px solid #0ecb81}
.alr{background:linear-gradient(90deg,rgba(246,70,93,.13),rgba(246,70,93,0) 70%);border-radius:18px;margin:4px -18px 0;padding:20px 18px!important}
.alr.au{background:linear-gradient(90deg,rgba(14,203,129,.12),rgba(14,203,129,0) 70%)}.alr.push{box-shadow:inset 0 0 0 3px #f6465d}.alr.au.push{box-shadow:inset 0 0 0 3px #0ecb81}
.sec.red::before{background:#f6465d}
.hist{margin-top:18px;font-size:26px;color:#d9c9f5;background:rgba(155,123,255,.09);border:2px solid #3a3157;border-radius:14px;padding:12px 18px;line-height:1.5}
.lv .tr b{color:#f6465d}.lv .tu b{color:#0ecb81}.lv .rt2 b{color:#26c0a8}.lv .gy b{color:#b7bdc6}"""
ACHIP = {"持续中": "obs", "首次进入": "ent", "离开后重新进入": "ent", "收盘跌破": "brk", "收盘站上": "upb", "规则A二次站上": "upb",
         "确认失败": "obs", "规则A作废": "obs"}


def achip(x):
    if x["state"] == "确认成功":
        return "ok2" if x["side"] == "down" else "ok3"
    return ACHIP.get(x["state"], "obs")


def alert_head():
    if not AL:
        return ""
    p = sum(1 for x in AL if x.get("push"))
    return f'<b class="rd">🚨 {len(AL)} 条警报{f"（今日新 {p}）" if p else ""}</b> · '


ALFOOT = ("<b>形态警报</b>：地板型破位 / 天花板突破（2026-12-07 定稿），触点看针尾、破位看收盘；加密双向，一级 BTC 7% / 其他 8%，上涨突破确认失败后 10 天内可再确认一次；"
          "股票只看上涨，一级 5%；持续中的每天显示，确认后显示到回踩挂单期结束；走势预测按认可案例统计。<br>\n") if AL else ""
data_d = meta.get("bars_date") or max((v["t"][-1] for s, v in bars.items() if not s.endswith("-USD")), default="")
n_all = len(items) + len(SUP)
st_all = [it["status"] for it in items] + [sup_status(x)[0] for x in SUP]
H = [f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}{CSS_AL if AL else ""}{PLAN_CSS if readf(a.plan) else ""}</style></head><body><div class="wrap">',
     '<div class="kicker">机会总榜 · 形态 + 支撑位</div>', f'<div class="date">{NOW:%Y-%m-%d %H:%M}</div>',
     f'<div class="sub">{alert_head()}<b>{n_all} 只</b> ≥2R（按目标2） · 形态 {len(items)} · 支撑位 {len(SUP)}</div>', '<div class="legend">']
if AL:
    H.append(f'<span class="l5">警报 {len(AL)}</span>')
for lab, cls in (("可进场", "l1"), ("扫止损收回", "l2"), ("等回踩", "l3")):
    if st_all.count(lab):
        H.append(f'<span class="{cls}">{"⚡ " if lab == "扫止损收回" else ""}{lab} {st_all.count(lab)}</span>')
if data_d:
    H.append(f'<span class="l4">数据 {data_d[5:]} 收盘</span>')
H.append('</div><div class="hr"></div><div class="sec">总榜 <small>' + ('警报置顶 · 再形态、后支撑位' if AL else '先形态、后支撑位')
         + ' · 形态按现价距止损 · 支撑位按盈亏比</small></div><div class="rank">')
if AL:
    H.append(f'<div class="grp"><span class="gt g-a">形态警报</span><span class="gn">{len(AL)} 条 · 地板型破位 / 天花板突破</span></div>')
    for x in AL:
        dn = x["side"] == "down"
        H.append(f'<div class="row alr{"" if dn else " au"}{" push" if x.get("push") else ""}"><div class="r1"><span class="no a">{E(x["id"])}</span>'
                 f'<span class="tk">{E(x["code"])}</span><span class="src {"s-a" if dn else "s-u"}">{"下跌" if dn else "上涨"}一级 · '
                 f'{"地板" if dn else "天花板"} {fp(x["level"])}{E(x.get("sch_tag", ""))}</span><span class="st {achip(x)}">{E(x["chip"])}</span>'
                 f'<span class="rr {"rd" if dn else "gn"}">距 {pct(x["dist"])}</span></div><div class="r2">{x["r2"]}</div></div>')
H.append(f'<div class="grp"><span class="gt g-p">形态扫描</span><span class="gn">{len(items)} 只 · 主观画线 · 通道下半部</span></div>')
if not items:
    H.append(f'<div class="empty">{E(a.note or "今日无符合条件的形态机会")}</div>')
for i, it in enumerate(items, 1):
    extra = ""
    if it["sym"] in dup:
        x = dup[it["sym"]]; extra = f'<span class="src s-s">+支撑位 {fp(x["sup"])} · {x["rr"]:.1f}R</span>'
    H.append(f'<div class="row"><div class="r1"><span class="no">{i:02d}</span><span class="tk">{E(it["code"])}</span>'
             f'<span class="src s-p">{E(it.get("pat", ""))}</span>{extra}{NEWB if it.get("new") else ""}'
             f'{st_badge(it["status"], it.get("status_note", ""))}{rr_badge(it)}</div>'
             f'<div class="r2">现价 <b>{fp(it["px"])}</b> · 入 <b>{fp(it["entry"])}</b> 损 <b>{fp(it["stop"])}</b> 标1 <b>{fp(it["t1"])}</b> '
             f'标2 <b>{fp(it["t2"])}</b> · 财报 {earn_txt(it.get("earn"), short=True)}</div></div>')
H.append(f'<div class="grp"><span class="gt g-s">支撑位扫描</span><span class="gn">{len(SUP)} 只 · 量级关口 ≥2.5R</span></div>')
if not SUP:
    H.append(f'<div class="empty">{E(scan_msg or "今日无 ≥2.5R 的量级关口支撑位机会")}</div>')
for j, x in enumerate(SUP, len(items) + 1):
    s_, n_ = sup_status(x); e = bars.get(x["sym"], {}).get("earn")
    gap = (x["sup"] / x["px"] - 1) * 100
    H.append(f'<div class="row"><div class="r1"><span class="no">{j:02d}</span><span class="tk">{E(code(x["sym"]))}</span>'
             f'<span class="src s-s">{E(x["basis"])}</span>{NEWB if x["new"] else ""}{st_badge(s_, n_)}'
             f'<span class="rr">{x["rr"]:.1f}R</span></div><div class="r2">现价 <b>{fp(x["px"])}</b> · 撑 <b>{fp(x["sup"])}</b> {pct(gap)} · '
             f'入 <b>{fp(x["entry"])}</b> 损 <b>{fp(x["stop"])}</b> 标 <b>{fp(x["t"]) if x["t"] else "—"}</b>{("（" + E(x["ts"]) + "）") if x["ts"] else ""} · '
             f'财报 {earn_txt(e, short=True)}</div></div>')
skip = meta.get("skip") or {}
if skip or meta.get("muted"):
    grp = {}
    for s, r in skip.items():
        grp.setdefault(r, []).append(code(s))
    txt = "；".join(f"{'、'.join(v)} {E(k)}" for k, v in grp.items())
    if meta.get("muted"):
        txt += ("；" if txt else "") + "屏蔽中 " + "、".join(code(s) for s in meta["muted"])
    H.append(f'<div class="miss"><b>形态未入选</b>：{txt}</div>')
H.append('</div>')
if readf(a.plan):
    H.append(plan_block(readf(a.plan)))
if AL:
    H.append('<div class="hr"></div><div class="sec red">形态警报 <small>地板型破位 / 天花板突破 · 规则已定稿 · 状态变化时推送</small></div>')
for x in AL:
    dn = x["side"] == "down"; lvn = "地板" if dn else "天花板"; e = x["exec"]; tch = x["touches"]
    deep = (min if dn else max)(tch, key=lambda z: z["p"])
    chg = x.get("chg")
    chg_h = f'<small class="{"dn" if chg < 0 else ""}">{pct(chg)}</small>' if chg is not None else ""
    chart = os.path.abspath(os.path.join(a.alerts, os.path.basename(x["chart"]))) if x.get("chart") else ""
    tags = [f'{len(tch)} 触点', f'一级 ≤{x["th"] * 100:.0f}%'] + ([f'{x["since"][5:]} 进入一级'] if x.get("since") else []) \
        + ([f'{"破位" if dn else "突破"} {x["brk"][5:]}'] if x.get("brk") else [])
    ent_v = fp(x["entry_close"]) if x.get("entry_close") else ("破位收盘" if dn else "突破收盘")
    ent_s = f'{x["entry"][5:]} 收盘' if x.get("entry") else "当天收盘价"
    rt_s = f'到 {x["retest_until"][5:]}' if x.get("retest_until") else ("破位后挂 1–7 天" if dn else "突破后挂 1–7 天")
    H.append(f'''<div class="card" style="--ac:{"#f6465d" if dn else "#0ecb81"}"><div class="h"><span class="no a">{E(x["id"])}</span><span class="tk">{E(x["code"])}</span>
<span class="nm">{E(x.get("name", ""))}</span><span class="st {"dn" if dn else "up"}">{"下跌" if dn else "上涨"}一级</span><span class="st {achip(x)}">{E(x["chip"])}</span>
<span class="rr {"rd" if dn else "gn"}">距{lvn} {pct(x["dist"])}</span></div>
<div class="px"><div><div class="lab">现价（{E(x["date"][5:])} 收盘）</div><div class="v">{fp(x["px"])}{chg_h}</div></div>
<div class="rt">{lvn} <b>{fp(x["level"])}</b>{E(x.get("sch_tag", ""))}（{deep["d"][5:]} 针尾）<br>{len(tch)} 触点 · {tch[0]["d"][5:]} → {tch[-1]["d"][5:]} · 跨 {x["span"]} 天<br>
离 2 年{"高" if dn else "低"}点 <b>{pct(x["ddx"])}</b>{" · 200 日线向下" if dn and x["sl200"] < 0 else ""}</div></div>
<div class="tags">{"".join(f"<span>{E(t)}</span>" for t in tags)}</div>
<div class="lv"><div class="{"tr" if dn else "tu"}">触发<b>{fp(e["trigger"])}</b><i>收盘{"跌破" if dn else "站上"}即触发</i></div>
<div class="gy">进场 1/3<b>{ent_v}</b><i>{ent_s}</i></div><div class="rt2">回踩挂 2/3<b>{fp(e["retest"][0])}–{fp(e["retest"][1])}</b><i>{rt_s}</i></div>
<div class="sl">止损<b>{fp(e["stop"])}</b><i>{lvn} {"×" if dn else "÷"}1.06</i></div></div>
<div class="hist">{E(x["proj_line"])}</div>
{f'<div class="chart"><img src="file://{chart}"></div>' if chart and os.path.exists(chart) else ""}
<div class="sum">{x["summary"]}</div></div>''')
if items:
    H.append('<div class="hr"></div><div class="sec">形态扫描 <small>主观画线 · 只在通道下半部、有独立支撑处做多</small></div>')
for i, it in enumerate(items, 1):
    ac = {"可进场": "#0ecb81", "扫止损收回": "#f0b90b"}.get(it["status"], "#848e9c")
    chg = it.get("chg")
    chg_h = f'<small class="{"dn" if chg < 0 else ""}">{pct(chg)}</small>' if chg is not None else ""
    sw = it.get("sweep") or {}
    swb = ""
    if sw:
        line = f'最低<b>{fp(sw["low"])}</b>扫掉止损<b>{fp(sw["stop"])}</b>，收盘<b>{fp(sw["close"])}</b>'
        if sw.get("new_stop") is not None:
            line += f'，新止损<b>{fp(sw["new_stop"])}</b>'
        swb = f'<div class="swb"><div class="t">⚡ 扫止损后收回 · {E(sw.get("date", ""))}</div><div class="l">{line}</div></div>'
    g = it["entry"] / it["px"] - 1
    sub = "现价附近" if g >= -0.03 else f"还差 {g * 100:.1f}%".replace("-", "−")
    chart = os.path.abspath(os.path.join(a.pat, it["chart"])) if it.get("chart") else ""
    extra = f'<br>另有支撑位扫描：<b>{fp(dup[it["sym"]]["sup"])}</b> 关口 {dup[it["sym"]]["rr"]:.1f}R' if it["sym"] in dup else ""
    H.append(f'''<div class="card" style="--ac:{ac}"><div class="h"><span class="no">{i:02d}</span><span class="tk">{E(it["code"])}</span>
<span class="nm">{E(it.get("name", ""))}</span>{st_badge(it["status"], it.get("status_note", ""))}<span class="rr">{it["rr"]:.1f}R</span></div>{swb}
<div class="px"><div><div class="lab">现价（{E(it.get("date", ""))} 收盘）</div><div class="v">{fp(it["px"])}{chg_h}</div></div>
<div class="rt">通道 下沿 <b>{fp(it["lo"])}</b> · 上沿 <b>{fp(it["up"])}</b><br>入场在通道 <b>{it["pos"] * 100:.0f}%</b> 位置<br>支撑：<b>{E(it.get("why", ""))}</b>{extra}</div></div>
<div class="tags">{"".join(f"<span>{E(t)}</span>" for t in it.get("tags", []))}</div>
<div class="lv"><div>入场<b>{fp(it["entry"])}</b><i>{sub}</i></div><div class="sl">止损<b>{fp(it["stop"])}</b><i>{E(it.get("stop_note", ""))}</i></div>
<div class="ok">目标1<b>{fp(it["t1"])}</b><i>{it.get("rr1", 0):.1f}R</i></div><div class="tg">目标2<b>{fp(it["t2"])}</b><i>{it["rr"]:.1f}R</i></div></div>
<div class="earn">{earn_txt(it.get("earn"), it.get("earn_note", "").startswith("Yahoo"))}</div>
{f'<div class="chart"><img src="file://{chart}"></div>' if chart and os.path.exists(chart) else ""}
<div class="sum">{it.get("summary", "")}</div></div>''')
H.append('<div class="hr"></div>')
if a.event and os.path.exists(a.event) and os.path.getsize(a.event) > 0:
    trim(a.event, a.out + ".ev.png")
    H.append(f'<div class="ev"><img src="file://{os.path.abspath(a.out + ".ev.png")}"></div><div class="hr"></div>')
elif readf(a.event_text):
    H.append(md_block("事件驱动", readf(a.event_text)))
if readf(a.div):
    H.append(md_block("分红套利", readf(a.div)))
H.append(f'''<div class="foot"><b>口径</b>：形态盈亏比 =（目标2 − 入场）÷（入场 − 止损），≥2R 才列；只在通道下半部（对数位置 ≤50%）且有独立支撑处做多，不在上沿做多；
现价高于入场 10% 以上不列；止损放在入场依托的支撑下方，盘中跌破即出（股票、加密相同）；⚡ = 昨天的止损被今天下影线扫掉、收盘收回。
支撑位：入场 = 支撑 + 0.1ATR，止损 = 支撑 − 0.5ATR（多次测试的支撑 −0.8ATR），≥2.5R 才列。<br>
{ALFOOT}<b>价格</b>：≥100万 用「万」取整，10万~100万 用「万」保留 1 位小数，≥50 取整，&lt;50 最多 1 位小数 · 现价为最近一个已收盘交易日{(f"（{data_d[5:]}）") if data_d else ""}，加密为台北 07:50 时的 UTC 日K</div>
</div></body></html>''')
page = "\n".join(H)
open(a.out + ".html", "w", encoding="utf-8").write(page)
with sync_playwright() as p:
    try:
        b = p.chromium.launch()
    except Exception:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    pg = b.new_page(viewport={"width": 1206, "height": 900}, device_scale_factor=1)
    pg.goto("file://" + os.path.abspath(a.out + ".html"))
    pg.wait_for_timeout(600)
    pg.screenshot(path=a.out, full_page=True)
    b.close()
for f in (a.out + ".html", a.out + ".ev.png"):
    if os.path.exists(f):
        os.remove(f)
im = Image.open(a.out)
print("ok", a.out, im.size, f"形态 {len(items)} · 支撑位 {len(SUP)} · 合并 {len(dup)}")
