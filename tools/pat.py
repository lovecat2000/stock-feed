# -*- coding: utf-8 -*-
"""形态扫描引擎(晨报合成 D 段)。主观部分(画哪条通道、入场/止损/目标、文字)由会话写进 plans.json,
本脚本只做确定性的事: 读数据、算通道位置/盈亏比、按规则过滤、扫止损判断、画图、写 patterns.json 和 Pine。
  python3 pat.py grid  <repo> <outdir>              9 宫格初筛图 + 昨日计划今天的结果
  python3 pat.py build <repo> <plans.json> <outdir>  计算/过滤/画图 → outdir/patterns.json, charts/, claude.pine, tv.txt, pat_summary.txt
  python3 pat.py tv    <repo> <scan.md> <outdir>     形态 + 支撑位入选 → outdir/tv_all.txt(TradingView 代码)
规则: 只在通道下半部(对数位置 ≤50%)做多; 现价高于入场 >10% 不列; 目标2 盈亏比 ≥2R;
      止损在入场依托的支撑下方, 盘中跌破即出; 扫止损 = 今天最低 < 昨天止损 且 收盘 > 昨天止损 且 收在当天振幅 ≥50%
"""
import glob, json, math, os, sys
from datetime import datetime, timedelta, timezone, time as dtime
from zoneinfo import ZoneInfo
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm

TZ = timezone(timedelta(hours=8))
MAX_POS, MAX_GAP, MIN_RR, GO_GAP = 0.50, 0.10, 2.0, 0.03
BG, GRID, TXT, UP, DN = "#181a20", "#262a33", "#848e9c", "#8a8f98", "#f6465d"
W_, R_, G_, Y_, BL, GR, SG = "#eaecef", "#f6465d", "#0ecb81", "#f0b90b", "#1e6fe0", "#5e6673", "#0b8a5a"
FP = (glob.glob("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc") + glob.glob("/usr/share/fonts/**/NotoSansCJK*Bold*", recursive=True)
      + glob.glob("/usr/share/fonts/**/NotoSansCJK*.tt[cf]", recursive=True) + glob.glob("/usr/share/fonts/**/*CJK*", recursive=True))
if FP:
    fm.fontManager.addfont(FP[0])
    matplotlib.rcParams["font.family"] = [fm.FontProperties(fname=FP[0]).get_name()]
matplotlib.rcParams["axes.unicode_minus"] = False
CN = {"NVDA": "英伟达", "GOOGL": "谷歌", "GOOG": "谷歌", "AMD": "超威", "TSM": "台积电", "INTC": "英特尔", "MU": "美光",
      "SNDK": "闪迪", "005930.KS": "三星电子", "000660.KS": "SK海力士", "SPY": "标普500", "QQQ": "纳指100", "SPCX": "SpaceX",
      "LITE": "Lumentum", "ALAB": "Astera Labs", "CRDO": "Credo", "CRCL": "Circle", "SOXL": "半导体3倍", "BTC-USD": "比特币", "ETH-USD": "以太坊"}
TV_EX = {"SPY": "AMEX", "SOXL": "AMEX", "TSM": "NYSE", "CRCL": "NYSE", "QQQ": "NASDAQ"}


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


def code(s):
    return s.split(".")[0].replace("-USD", "")


def tvsym(s):
    if s.endswith(".KS") or s.endswith(".KQ"):
        return "KRX:" + s.split(".")[0]
    if s.endswith("-USD"):
        return "BINANCE:" + s[:-4] + "USDT"
    return TV_EX.get(s, "NASDAQ") + ":" + s


def bar_hours(gen, day):
    """feed 生成时, 那根 UTC 日K(day)已经走了几小时; 解析失败返回 0"""
    try:
        g = datetime.fromisoformat(gen).astimezone(timezone.utc)
        return (g - datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)).total_seconds() / 3600
    except Exception:
        return 0


def load(repo):
    B = json.load(open(f"{repo}/bars.json", encoding="utf-8"))
    FJ = json.load(open(f"{repo}/feed.json", encoding="utf-8"))
    F = {i["sym"]: i for i in FJ["items"]}
    gen = (FJ.get("meta") or {}).get("generated", "")
    # 加密: bars 去掉了未收盘的 UTC 日K。feed 的当日K 已走满 ≥20 小时(07:50 推送, 差 10 分钟收盘)才补上;
    # 08:30 推送时 bars 已含昨天的完整K线, feed 那根只走了半小时, 不补(否则昨日计划只对照这半小时K线, 漏掉整天)
    for s, v in B["items"].items():
        if s.endswith("-USD") and s in F and F[s].get("bar") and v["t"][-1] < F[s]["date"] \
                and bar_hours(gen, F[s]["date"]) >= 20:
            b = F[s]["bar"]
            for k, x in zip("tohlcv", [F[s]["date"], b["o"], b["h"], b["l"], b["c"], b.get("v", 0)]):
                v[k] = v[k] + [x]
    try:
        mute = json.load(open(f"{repo}/mute.json", encoding="utf-8")).get("items", {})
    except Exception:
        mute = {}
    try:
        prev = json.load(open(f"{repo}/patterns.json", encoding="utf-8"))
        if (prev.get("meta") or {}).get("v", 1) < 2:   # 旧样例格式, 不当作昨日计划
            prev = {"items": [], "meta": {"generated": "旧样例(忽略)"}}
    except Exception:
        prev = {"items": []}
    return B, F, mute, prev


def today():
    return datetime.now(TZ).date().isoformat()


def chg_of(v):
    """最后一根收盘相对前一根的涨跌%(按 bars, 与图上的收盘一致; feed 的 chg 在 08:30 推送时是韩股盘中)"""
    c = v["c"]
    return round((c[-1] / c[-2] - 1) * 100, 2) if len(c) >= 2 and c[-2] else None


def muted(mute):
    t = today()
    return {s: m for s, m in mute.items() if str(m.get("until", "")) >= t}


def arr(v):
    D = {k: np.array(v[k], float) for k in "ohlc"}
    D["t"] = np.array([datetime.strptime(x, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() for x in v["t"]])
    return D


def di(t, d):
    """日期 → 下标; 接受 YYYY-MM-DD 或 MM-DD(取最近一个)"""
    d = str(d)
    if len(d) == 10:
        return t.index(d)
    c = [i for i, x in enumerate(t) if x[5:] == d]
    if not c:
        raise ValueError(f"找不到日期 {d}")
    return c[-1]


def chan(v, spec):
    """spec = {"up": [d1, d2] 或 [d1, 每根K线对数斜率], "lo": 低点日期 或 对数偏移(负数)}
    上沿: 过两个高点的对数直线; 下沿: 平行线, 过 lo 那天的低点"""
    t, h, l = v["t"], np.array(v["h"], float), np.array(v["l"], float)
    up, lo = spec["up"], spec["lo"]
    a = di(t, up[0])
    if isinstance(up[1], (int, float)):
        sl = float(up[1])
    else:
        b = di(t, up[1])
        sl = math.log(h[b] / h[a]) / (b - a)
    U = lambda i: h[a] * math.exp(sl * (i - a))
    if isinstance(lo, (int, float)):
        d, li = float(lo), a
    else:
        li = di(t, lo)
        d = math.log(l[li] / U(li))
    N = len(t)
    return dict(a=a, ha=float(h[a]), sl=sl, d=d, li=li, up=U(N - 1), lo=U(N - 1) * math.exp(d), U=U,
                full={"up": [t[a], up[1] if isinstance(up[1], (int, float)) else t[di(t, up[1])]],
                      "lo": lo if isinstance(lo, (int, float)) else t[li]})


def plot(D, nshow, fn, chans=(), levels=(), marks=(), title="", lvl_start=None, ylo_pad=0.93, small=False):
    o, h, l, c, t = [D[k] for k in "ohlct"]
    N = len(c); nshow = min(nshow, N); s = N - nshow
    fig = plt.figure(figsize=(11.1, 6.2), dpi=100, facecolor=BG)
    ax = fig.add_axes([0.012, 0.075, 0.80, 0.86 if title else 0.905]); ax.set_facecolor(BG)
    X = lambda i: i - s
    for i in range(s, N):
        col = UP if c[i] >= o[i] else DN
        ax.vlines(X(i), l[i], h[i], color=col, lw=1.3, zorder=3)
        lo_, hi_ = min(o[i], c[i]), max(o[i], c[i])
        ax.add_patch(plt.Rectangle((X(i) - 0.33, lo_), 0.66, max(hi_ - lo_, hi_ * 0.0015), color=col, zorder=4))
    for p, colr in ((24, "#00bcd4"), (55, "#ff5252"), (120, "#4caf50")):
        mm = np.full(N, np.nan)
        if N >= p:
            mm[p - 1:] = np.convolve(c, np.ones(p) / p, "valid")
        ax.plot([X(i) for i in range(s, N)], mm[s:], color=colr, lw=1.6, alpha=0.85, zorder=2)
    xr = X(N - 1) + 13
    for (a, ha, sl, d, i0, i1) in chans:
        U = lambda x: ha * np.exp(sl * (x + s - a))
        x0 = max(X(i0), -1); ax.plot([x0, xr], [U(x0), U(xr)], color="white", ls=(0, (6, 4)), lw=2, alpha=0.92, zorder=5)
        x1 = max(X(i1), -1); ax.plot([x1, xr], [U(x1) * np.exp(d), U(xr) * np.exp(d)], color="white", ls=(0, (6, 4)), lw=2, alpha=0.92, zorder=5)
    lab = []
    for (p, txt, colr, lw) in levels:
        x0 = X(lvl_start if lvl_start is not None else N - 1)
        ax.plot([x0, xr], [p, p], color=colr, lw=lw, solid_capstyle="butt", zorder=6)
        lab.append((p, txt, colr))
    for (i, p, txt, colr, pos) in marks:
        if i < s:
            continue
        ax.annotate(txt, (X(i), p), xytext=(0, -26 if pos == "below" else 22), textcoords="offset points", ha="center", va="center",
                    fontsize=13, color="white", bbox=dict(boxstyle="round,pad=0.28", fc=colr, ec="none"), zorder=8)
    ax.set_yscale("log"); ax.set_xlim(-1, xr + 0.5)
    ylo = min([l[s:].min()] + [p for p, *_ in levels]); yhi = max([h[s:].max()] + [p for p, *_ in levels])
    ax.set_ylim(ylo * ylo_pad, yhi * 1.075)
    ticks = list(range(0, nshow, 10)); ax.set_xticks(ticks)
    ax.set_xticklabels([datetime.fromtimestamp(t[s + i], timezone.utc).strftime("%m-%d") for i in ticks], color=TXT, fontsize=14)
    ax.yaxis.set_major_locator(matplotlib.ticker.NullLocator()); ax.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.tick_params(axis="x", colors=TXT, length=0); ax.grid(axis="x", color=GRID, lw=0.8)
    for sp in ax.spines.values():
        sp.set_visible(False)
    gut = fig.add_axes([0.815, 0.075, 0.185, 0.86 if title else 0.905]); gut.set_facecolor(BG)
    gut.set_ylim(ax.get_ylim()); gut.set_yscale("log"); gut.axis("off"); gut.set_xlim(0, 1)
    allp = sorted(lab + [(c[-1], "现价 " + fp(c[-1]), Y_)], key=lambda z: z[0])
    lo_, hi_ = np.log(ax.get_ylim()); minsep = (hi_ - lo_) * 0.075; ys = []
    for p, txt, colr in allp:
        y = np.log(p)
        if ys and y - ys[-1] < minsep:
            y = ys[-1] + minsep
        ys.append(y)
    for (p, txt, colr), y in zip(allp, ys):
        gut.plot([0, 0.06], [p, np.exp(y)], color=colr, lw=1.2)
        gut.text(0.08, np.exp(y), txt, color=colr, fontsize=15, va="center", ha="left", fontweight="bold")
    if title:
        fig.text(0.012, 0.965, title, color=Y_, fontsize=19 if not small else 24, fontweight="bold", va="center")
    fig.savefig(fn, facecolor=BG); plt.close(fig)


def outcome(v, it):
    """昨天的计划在最新一根 K 线上的结果; 没有新 K 线(周末/假日)时返回 None"""
    if not it or it.get("date") == v["t"][-1][5:]:
        return None
    o, h, l, c = (float(v[k][-1]) for k in "ohlc")
    st, e = it.get("stop"), it.get("entry")
    if st is None:
        return None
    rng = h - l
    cpos = (c - l) / rng if rng > 0 else 0
    if l < st and c > st and cpos >= 0.5:
        return dict(kind="sweep", date=v["t"][-1][5:], low=l, stop=st, close=c, cpos=round(cpos, 2))
    if l <= st:
        return dict(kind="stop", date=v["t"][-1][5:], low=l, stop=st, close=c)
    if it.get("t2") and h >= it["t2"]:
        return dict(kind="t2", date=v["t"][-1][5:])
    if it.get("t1") and h >= it["t1"]:
        return dict(kind="t1", date=v["t"][-1][5:])
    if e and l <= e:
        return dict(kind="fill", date=v["t"][-1][5:])
    return dict(kind="none")


def cmd_grid(repo, out):
    B, F, mute, prev = load(repo)
    os.makedirs(out, exist_ok=True)
    mt = muted(mute)
    P = {it["sym"]: it for it in prev.get("items", [])}
    syms = [s for s in B["items"] if s not in mt]
    print(f"数据 {B['meta'].get('generated')} · {len(B['items'])} 只 · 屏蔽中 {len(mt)}: {', '.join(mt) or '无'}")
    print(f"昨日 patterns.json: {prev.get('meta', {}).get('generated', '无')} · {len(P)} 只")
    files = []
    for s in syms:
        v = B["items"][s]; D = arr(v); c = D["c"][-1]
        ch, info = [], ""
        it = P.get(s)
        if it and it.get("spec"):
            try:
                C = chan(v, it["spec"])
                pos = math.log(c / C["lo"]) / math.log(C["up"] / C["lo"])
                ch = [(C["a"], C["ha"], C["sl"], C["d"], C["a"], max(C["a"], C["li"] - 8))]
                info = f" · 昨日通道位置 {pos * 100:.0f}%"
            except Exception as ex:
                info = f" · 昨日通道失效({ex})"
        oc = outcome(v, it) if it else None
        note = ""
        if oc:
            note = {"sweep": f" · ⚡扫止损收回(最低 {fp(oc.get('low', 0))} < 止损 {fp(it['stop'])}, 收 {fp(c)})",
                    "stop": f" · 止损出局(最低 {fp(oc.get('low', 0))} ≤ {fp(it['stop'])})", "t2": " · 到目标2",
                    "t1": " · 到目标1", "fill": " · 已成交", "none": ""}[oc["kind"]]
        chg = chg_of(v)
        print(f"{s:10s} {v['t'][-1]} 收 {fp(c):>8s} {'' if chg is None else f'{chg:+.1f}%':>7s}{info}{note}"
              + (f" · 昨日计划 入{fp(it['entry'])} 损{fp(it['stop'])} 标2 {fp(it['t2'])}" if it and it.get("entry") else ""))
        h_, l_, n_ = D["h"], D["l"], len(D["c"])
        sl_ = [f"{v['t'][i][5:]}:{l_[i]:.6g}" for i in range(max(0, n_ - 120), n_) if l_[i] == l_[max(0, i - 5):i + 6].min()]
        sh_ = [f"{v['t'][i][5:]}:{h_[i]:.6g}" for i in range(max(0, n_ - 120), n_) if h_[i] == h_[max(0, i - 5):i + 6].max()]
        print(f"    波段低点 {' '.join(sl_)}\n    波段高点 {' '.join(sh_)}\n    近5日 "
              + " ".join(f"{v['t'][i][5:]}(高{h_[i]:.6g} 低{l_[i]:.6g} 收{D['c'][i]:.6g})" for i in range(n_ - 5, n_)))
        fn = f"{out}/t_{code(s)}.png"
        plot(D, 120, fn, chans=ch, title=f"{code(s)} {fp(c)} {'' if chg is None else f'{chg:+.1f}%'}{info}", ylo_pad=0.95, small=True)
        files.append(fn)
    carry = []
    for s, it in P.items():
        if s in mt or s not in B["items"] or not it.get("spec"):
            continue
        carry.append(dict(sym=s, pat=it.get("pat", ""), spec=it["spec"], entry=it["entry"], why=it.get("why", ""), stop=it["stop"],
                          t1=it["t1"], t2=it["t2"], tags=it.get("tags", []), marks=it.get("marks", []), summary=it.get("summary", ""),
                          no_new_bar=it.get("date") == B["items"][s]["t"][-1][5:]))
    json.dump(dict(items=carry), open(f"{out}/prev_plans.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"昨日计划(plans.json 格式) → {out}/prev_plans.json · {len(carry)} 只, 其中没有新K线 {sum(1 for c in carry if c['no_new_bar'])} 只")
    from PIL import Image
    for g in range(0, len(files), 9):
        ims = [Image.open(x) for x in files[g:g + 9]]; w, h = ims[0].size
        T = Image.new("RGB", (w * 3, h * 3), "#0b0e11")
        for i, im in enumerate(ims):
            T.paste(im, ((i % 3) * w, (i // 3) * h))
        T.resize((w * 3 // 2, h * 3 // 2)).save(f"{out}/grid{g // 9 + 1}.png")
        print("grid", f"{out}/grid{g // 9 + 1}.png", [code(s) for s in syms[g:g + 9]])


def bar_ms(sym, d):
    if sym.endswith("-USD") or "." in sym:
        dt = datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    else:
        dt = datetime.combine(datetime.strptime(d, "%Y-%m-%d").date(), dtime(9, 30), ZoneInfo("America/New_York"))
    return int(dt.timestamp() * 1000)


def pine(items, asof):
    q = lambda s: str(s).replace("\\", "").replace('"', "'")
    L = ['//@version=6',
         'indicator("Claude主观标注", shorttitle="主观标注", overlay=true, max_lines_count=200, max_labels_count=200)',
         'showPlan = input.bool(true, "显示进场/止损/目标线")', 'showTb   = input.bool(true, "显示说明表")',
         'planPt   = input.int(15, "进场/止损/目标 字号(磅)", minval=8, maxval=40)',
         'cW = color.new(color.white, 0)', 'cG = color.new(#00c853, 0)', 'cR = color.new(#e53935, 0)', 'cB = color.new(#1e88e5, 0)',
         'cY = color.new(#f0b90b, 0)', 'cGr = color.new(#9e9e9e, 0)', 'DAY = 86400000', '',
         'L(int t1, float p1, int t2, float p2, color col) =>',
         '    line.new(t1, p1, t2, p2, xloc=xloc.bar_time, color=col, style=line.style_dashed, width=2, extend=extend.right)',
         'M(int t, float p, string txt, color col, bool below) =>',
         '    label.new(t, p, txt, xloc=xloc.bar_time, style=below ? label.style_label_up : label.style_label_down, color=col, textcolor=color.white, size=size.small)',
         'H(int t, float p, color col, string txt) =>', '    if showPlan',
         '        line.new(t, p, t + 25 * DAY, p, xloc=xloc.bar_time, color=col, style=line.style_solid, width=2)',
         '        label.new(t + 25 * DAY, p, txt, xloc=xloc.bar_time, style=label.style_label_left, color=color.new(color.black, 100), textcolor=col, size=planPt, text_formatting=text.format_bold)',
         '', 'var table tb = table.new(position.top_right, 1, 3, bgcolor=color.new(color.black, 15), border_width=0)',
         'info(string a, string b, string c) =>', '    if showTb',
         '        table.cell(tb, 0, 0, a, text_color=color.white, text_size=size.normal, text_halign=text.align_left)',
         '        table.cell(tb, 0, 1, b, text_color=color.orange, text_size=size.small, text_halign=text.align_left)',
         '        table.cell(tb, 0, 2, c, text_color=color.silver, text_size=size.small, text_halign=text.align_left)',
         '', 'tk = syminfo.ticker', 'if barstate.islast']
    done = []
    for k, it in enumerate(items):
        P = it["_pine"]; tk = tvsym(it["sym"]).split(":")[1]
        L.append(f'    {"if" if k == 0 else "else if"} tk == "{tk}"')
        for (t1, p1, t2, p2) in P["lines"]:
            L.append(f"        L({t1}, {p1:.4f}, {t2}, {p2:.4f}, cW)")
        for (t, p, txt, col, below) in P["marks"]:
            L.append(f'        M({t}, {p:.4f}, "{q(txt)}", {col}, {"true" if below else "false"})')
        t0 = P["t_last"]
        for p, col, txt in ((it["entry"], "cW", f"入场 {fp(it['entry'])}"), (it["stop"], "cR", f"止损 {fp(it['stop'])}"),
                            (it["t1"], "cG", f"目标1 {fp(it['t1'])}"), (it["t2"], "cY", f"目标2 {fp(it['t2'])} ({it['rr']:.1f}R)")):
            L.append(f'        H({t0}, {float(p):.4f}, {col}, "{q(txt)}")')
        L.append(f'        info("Claude主观标注 · {q(code(it["sym"]))}", "截至 {asof} · {q(it["pat"])} · {it["rr"]:.1f}R", '
                 f'"入{q(fp(it["entry"]))} / 止损{q(fp(it["stop"]))} / 目标1 {q(fp(it["t1"]))} / 目标2 {q(fp(it["t2"]))}")')
        done.append(code(it["sym"]))
    L.append("    else" if items else "    if true")
    L.append(f'        info("Claude主观标注", "此股票暂无标注 · 截至 {asof}", "已标注: {" / ".join(done) or "无"}")')
    return "\n".join(L) + "\n"


def cmd_build(repo, plans_fn, out):
    B, F, mute, prev = load(repo)
    plans = json.load(open(plans_fn, encoding="utf-8"))
    os.makedirs(f"{out}/charts", exist_ok=True)
    mt = muted(mute)
    P = {it["sym"]: it for it in prev.get("items", [])}
    gen = datetime.now(TZ)
    bars_date = max(v["t"][-1] for s, v in B["items"].items() if not s.endswith("-USD"))
    ok, skip = [], dict(plans.get("skip") or {})
    for p in plans.get("items", []):
        s = p["sym"]
        if s in mt:
            continue
        if s not in B["items"]:
            print(f"❌ {s}: bars.json 里没有"); continue
        v = B["items"][s]; D = arr(v); N = len(D["c"]); px = float(D["c"][-1])
        try:
            C = chan(v, p["spec"])
        except Exception as ex:
            print(f"❌ {s}: 通道参数错误 {ex}"); skip[s] = "通道参数错误"; continue
        e, st, t1, t2 = (float(p[k]) for k in ("entry", "stop", "t1", "t2"))
        pos = math.log(e / C["lo"]) / math.log(C["up"] / C["lo"])
        gap = px / e - 1; R = e - st; rr = (t2 - e) / R if R > 0 else 0; rr1 = (t1 - e) / R if R > 0 else 0
        why = []
        if R <= 0 or not (t2 > t1 > e):
            why.append("点位顺序不对")
        if pos > MAX_POS:
            why.append(f"入场在通道 {pos * 100:.0f}%")
        if gap > MAX_GAP:
            why.append(f"现价高于入场 {gap * 100:.0f}%")
        if rr < MIN_RR:
            why.append(f"盈亏比 {rr:.1f}R")
        if px <= st:
            why.append("现价已在止损下方")
        flag = "✅" if not why else "❌"
        print(f"{flag} {s:10s} 位置{pos * 100:5.1f}% 现价/入场{gap * 100:+5.1f}% 风险{R / e * 100:4.1f}% T1 {rr1:.2f}R T2 {rr:.2f}R "
              f"下沿{fp(C['lo'])} 上沿{fp(C['up'])} 现{fp(px)} {'; '.join(why)}")
        if why:
            skip[s] = "，".join(why); continue
        prev_it = P.get(s); oc = outcome(v, prev_it) if prev_it else None
        sweep = None
        if oc and oc["kind"] == "sweep":
            sweep = dict(date=oc["date"], low=oc["low"], stop=oc["stop"], close=oc["close"], new_stop=st)
        g = e / px - 1
        status, note = ("扫止损收回", "") if sweep else (("可进场", "") if g >= -GO_GAP else ("等回踩", f"还差 {g * 100:.1f}%".replace("-", "−")))
        earn = v.get("earn"); ew = False; en = ""
        if earn:
            dd = (datetime.fromisoformat(earn).date() - gen.date()).days
            ew = dd <= 14; en = ("Yahoo 预估日期" if v.get("earn_est") else "")
        it = dict(sym=s, code=code(s), name=CN.get(s, v.get("name", "")), group="形态", status=status, status_note=note,
                  new=s not in P, tags=p.get("tags", []), date=v["t"][-1][5:], px=px, chg=chg_of(v),
                  entry_label="入场", entry=e, stop=st, stop_note=f"−{R / e * 100:.1f}%", t1=t1, t2=t2, rr=round(rr, 2), rr1=round(rr1, 2),
                  pos=round(pos, 3), lo=C["lo"], up=C["up"], why=p.get("why", ""), pat=p.get("pat", ""),
                  earn=earn, earn_note=en, earn_warn=ew, summary=p.get("summary", ""), chart=f"charts/{code(s)}.png",
                  spec=C["full"], marks=[[v["t"][di(v["t"], m[0])], m[1]] for m in p.get("marks", [])], sweep=sweep)
        # 图
        marks = [(C["a"], float(D["h"][C["a"]]), "压", GR, "above")]
        if not isinstance(p["spec"]["up"][1], (int, float)):
            b = di(v["t"], p["spec"]["up"][1]); marks.append((b, float(D["h"][b]), "压", GR, "above"))
        for m in p.get("marks", []):
            i = di(v["t"], m[0]); txt = m[1]
            if txt == "压":
                if i not in [x[0] for x in marks]:
                    marks.append((i, float(D["h"][i]), "压", GR, "above"))
            else:
                marks.append((i, float(D["l"][i]), txt, BL if txt in ("2B", "刺穿收回", "扫止损") else SG, "below"))
        nshow = int(min(max(N - C["a"] + 6, 50), 110))
        plot(D, nshow, f"{out}/{it['chart']}", chans=[(C["a"], C["ha"], C["sl"], C["d"], C["a"], max(C["a"], C["li"] - 8))],
             levels=[(t2, f"目标2 {fp(t2)}", Y_, 2.4), (t1, f"目标1 {fp(t1)}", G_, 2.2), (e, f"入场 {fp(e)}", W_, 2.2), (st, f"止损 {fp(st)}", R_, 2.2)],
             marks=marks, title=f"{code(s)} · {p.get('pat', '')} · {rr:.1f}R")
        # Pine 用的时间戳
        tl = bar_ms(s, v["t"][-1]); U = C["U"]
        it["_pine"] = dict(t_last=tl, lines=[(bar_ms(s, v["t"][C["a"]]), U(C["a"]), tl, U(N - 1)),
                                            (bar_ms(s, v["t"][max(C["a"], C["li"] - 8)]), U(max(C["a"], C["li"] - 8)) * math.exp(C["d"]), tl, U(N - 1) * math.exp(C["d"]))],
                           marks=[(bar_ms(s, v["t"][i]), pp, txt, "cGr" if txt == "压" else ("cB" if pos_ == "below" and txt != "撑" else "cG"), pos_ == "below")
                                  for (i, pp, txt, col, pos_) in marks])
        ok.append(it)
    ok.sort(key=lambda x: -x["rr"])
    for k, it in enumerate(ok, 1):
        it["rank"] = k
    # 昨天在榜、今天不在的: 写出结果
    for s, it in P.items():
        if s in mt or any(x["sym"] == s for x in ok) or s not in B["items"]:
            continue
        oc = outcome(B["items"][s], it)
        if oc and oc["kind"] == "stop":
            skip.setdefault(s, "止损出局")
        elif oc and oc["kind"] == "t2":
            skip.setdefault(s, "到目标2")
    asof = bars_date[5:]
    open(f"{out}/claude.pine", "w", encoding="utf-8").write(pine(ok, asof))
    for it in ok:
        it.pop("_pine", None)
    meta = dict(v=2, generated=gen.isoformat(timespec="seconds"), bars_date=bars_date,
                rule="只在通道下半部(≤50%)且有独立支撑处做多; 现价高于入场 >10% 不列; 目标2 ≥2R; 止损盘中跌破即出",
                skip=skip, muted=sorted(mt))
    json.dump(dict(meta=meta, items=ok), open(f"{out}/patterns.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(f"{out}/tv.txt", "w").write("\n".join(tvsym(it["sym"]) for it in ok) + "\n")
    lines = [f"形态扫描 {gen:%m-%d}：{len(ok)} 只（可进场 {sum(1 for i in ok if i['status'] == '可进场')} · 等回踩 "
             f"{sum(1 for i in ok if i['status'] == '等回踩')}" + (f" · 扫止损收回 {sum(1 for i in ok if i['sweep'])}" if any(i['sweep'] for i in ok) else "") + "）"]
    for it in ok:
        lines.append(f"{it['code']} {it['rr']:.1f}R {it['status']}{(' ' + it['status_note']) if it['status_note'] else ''}：入 {fp(it['entry'])} 损 {fp(it['stop'])} "
                     f"标1 {fp(it['t1'])} 标2 {fp(it['t2'])}" + (f"（⚡最低{fp(it['sweep']['low'])}扫掉止损{fp(it['sweep']['stop'])}，收盘{fp(it['sweep']['close'])}）" if it["sweep"] else ""))
    if skip:
        lines.append("未入选：" + "；".join(f"{code(s)} {r}" for s, r in skip.items()))
    if mt:
        lines.append("屏蔽中：" + "、".join(code(s) for s in mt))
    open(f"{out}/pat_summary.txt", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines)); print("ok", len(ok), "只 →", out)


def cmd_tv(repo, scan_md, out):
    """今日机会自选: 形态入选 + 支撑位入选 → TradingView 代码(一行一个)"""
    import re
    B = json.load(open(f"{repo}/bars.json", encoding="utf-8"))["items"]
    n2s = {v.get("name", s): s for s, v in B.items()}
    syms = [x.strip() for x in open(f"{out}/tv.txt", encoding="utf-8") if x.strip()] if os.path.exists(f"{out}/tv.txt") else []
    if os.path.exists(scan_md):
        for ln in open(scan_md, encoding="utf-8"):
            if ln.startswith("|") and re.match(r"\|\s*\d", ln):
                nm = re.sub(r"[🆕👀*\s]", "", ln.strip().strip("|").split("|")[1])
                t = tvsym(n2s.get(nm, nm))
                if t not in syms:
                    syms.append(t)
    open(f"{out}/tv_all.txt", "w").write("\n".join(syms) + "\n")
    print(json.dumps(syms))


if __name__ == "__main__":
    if sys.argv[1] == "grid":
        cmd_grid(sys.argv[2], sys.argv[3])
    elif sys.argv[1] == "build":
        cmd_build(sys.argv[2], sys.argv[3], sys.argv[4])
    elif sys.argv[1] == "tv":
        cmd_tv(sys.argv[2], sys.argv[3], sys.argv[4])
