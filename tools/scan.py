# -*- coding: utf-8 -*-
"""高盈亏比支撑位扫描(精简版) —— 读取 stock-feed 仓库的 feed.json,输出精简列表。
用法: python scan.py <repo_dir>
规则:
  候选  : 只看量级关口支撑(价格为单一有效数字的整数:100/500/9000/6万/90万/100万…),
          且距现价 ≤ 2.0 ATR(1.5~2.0 ATR 标 👀)
  入场  : min(现价, 支撑 + 0.1 ATR)
  过滤  : 现价/入场 - 1 > 10% 的不列(离入场太远)
  止损  : min(止损池, 支撑 - 0.5 ATR);测试≥2次的支撑改用 - 0.8 ATR
  目标  : 现价上方前 3 个阻力中,第一个盈亏比 ≥ 2.5R 的;没有则不显示。括号内为阻力来源
          (MA24/55/120=均线, 前高=前波段高点, 20日高, 密集=近120日成交密集区, 整档/量级关口=整数价)
  去重  : 每只票只保留距现价最近的一个合格支撑
  排序  : A 顺势 > B 逆势·假摔回收 > C 逆势,同级按距离;THIN(墙被吃薄)不显示
"""
import json
import math
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
NEAR_ATR, WATCH_ATR, MIN_RR, MAX_TARGETS = 1.5, 2.0, 2.5, 3
STALE_HOURS = 8
OLD_BAR_DAYS = 5          # 个股K线超过 5 天没更新视为数据异常(覆盖周末与连假)
MAX_GAP = 0.10            # 现价/入场 - 1 超过 10% 不列


def fmt(v):
    a = abs(v)
    if a >= 1000: return f"{v:,.0f}"
    if a >= 100: return f"{v:.1f}"
    return f"{v:.2f}"


def is_round(p):
    """量级关口:单一有效数字的整数价,如 100 500 9000 60000 900000 1000000"""
    if not p or p < 1:
        return False
    e = 10 ** math.floor(math.log10(p) + 1e-9)
    q = p / e
    return abs(q - round(q)) < 1e-6 and 1 <= round(q) <= 9


def full_lbl(s):
    """完整标签,如 '整档·破而复立·试3↑·3重底·回1/3'"""
    return "·".join(s.get("kinds") or [s["lbl"]])


def src_short(src):
    """阻力来源去掉密集区占比,如 'MA24+密集3.6%+前高' → 'MA24+密集+前高'"""
    return re.sub(r"密集[\d.]+%", "密集", src)


def evaluate(it):
    px, atr = it["px"], it["atr"]
    if not px or not atr:
        return []
    out = []
    for s in it["sup"]:
        d_atr = (px - s["p"]) / atr
        if d_atr > WATCH_ATR or s.get("flag") == "THIN" or not is_round(s["p"]):
            continue
        entry = min(px, s["p"] + 0.1 * atr)
        if px / entry - 1 > MAX_GAP:
            continue
        k = 0.8 if (s.get("tests") or 0) >= 2 else 0.5
        stop = s["p"] - k * atr
        if s.get("pool") is not None:
            stop = min(stop, s["pool"])
        risk = entry - stop
        if risk <= 0:
            continue
        tg = [(r["p"], r["src"], (r["p"] - entry) / risk) for r in it["res"] if r["p"] > entry]
        t = next((x for x in tg[:MAX_TARGETS] if x[2] >= MIN_RR), None)
        if not t:
            continue
        counter = (it["signal"] == "COUNTER" or not it.get("trend_ok")
                   or it.get("seg") != "up")
        tier = "A" if not counter else ("B" if s.get("flag") == "FAKE" else "C")
        out.append({"name": it["name"], "cat": it["cat"], "px": px, "sup": s["p"],
                    "lbl": full_lbl(s), "d_atr": d_atr, "entry": entry, "stop": stop,
                    "stop_pct": risk / entry * 100, "t": t, "tier": tier,
                    "key": f"{it['sym']}@{round(s['p'], 4)}"})
    return out


def load(repo, rev=None):
    if rev is None:
        with open(f"{repo}/feed.json", encoding="utf-8") as f:
            return json.load(f)
    r = subprocess.run(["git", "-C", repo, "show", f"{rev}:feed.json"], capture_output=True)
    return json.loads(r.stdout.decode("utf-8")) if r.returncode == 0 else None


def main():
    repo = sys.argv[1] if len(sys.argv) > 1 else "."
    now = datetime.now(TZ)
    cur = load(repo)
    meta = cur["meta"]
    gen = datetime.fromisoformat(meta["generated"])
    age_h = (now - gen).total_seconds() / 3600
    if age_h > STALE_HOURS:
        print(f"⚠️ 支撑位扫描：数据已 {age_h:.0f} 小时未更新(生成于 {gen:%m-%d %H:%M}),"
              f"服务器导出/推送可能中断,今日不出信号。")
        return

    prev = load(repo, "HEAD~1")
    prev_keys = {c["key"] for it in (prev or {}).get("items", []) for c in evaluate(it)}

    cutoff = now.date() - timedelta(days=OLD_BAR_DAYS)
    items = [it for it in cur["items"]
             if datetime.strptime(it["date"], "%Y-%m-%d").date() >= cutoff]
    old = [it["name"] for it in cur["items"] if it not in items]

    order = {"A": 0, "B": 1, "C": 2}
    best = {}
    for it in items:
        cs = evaluate(it)
        if cs:
            best[it["sym"]] = min(cs, key=lambda c: c["d_atr"])
    cands = sorted(best.values(), key=lambda c: (order[c["tier"]], c["d_atr"]))
    n_new = sum(1 for c in cands if c["key"] not in prev_keys) if prev else 0

    TIER = {"A": ("🟢", "顺势"), "B": ("🟡", "假摔回收"), "C": ("⚪", "逆势")}
    cnt = {k: sum(1 for c in cands if c["tier"] == k) for k in "ABC"}
    L = [f"## 📊 支撑位扫描 · {gen:%Y-%m-%d %H:%M}",
         f"**{len(cands)} 只 ≥2.5R**" + (f" ｜ 🆕 新进入 **{n_new}**" if n_new else "")
         + f" ｜ 🟢 顺势 {cnt['A']} · 🟡 假摔回收 {cnt['B']} · ⚪ 逆势 {cnt['C']}"]
    if not cands:
        L += ["", "今日无 ≥2.5R 的量级关口支撑位机会。"]
    hdr = ["| # | 标的 | 现价 | 支撑位 | 依据 | 距离 | 入场 | 止损 | 目标 | 盈亏比 |",
           "|:-:|:--|--:|--:|:--|:-:|--:|--:|--:|:-:|"]
    i = 0
    for k in "ABC":
        grp = [c for c in cands if c["tier"] == k]
        if not grp:
            continue
        L += ["", f"### {TIER[k][0]} {TIER[k][1]}"] + hdr
        for c in grp:
            i += 1
            tag = ("🆕 " if prev and c["key"] not in prev_keys else "") + \
                  ("👀 " if c["d_atr"] > NEAR_ATR else "")
            L.append(f"| {i} | {tag}**{c['name']}** | {fmt(c['px'])} | {fmt(c['sup'])} | {c['lbl']} "
                     f"| {c['d_atr']:.1f} ATR | {fmt(c['entry'])} | {fmt(c['stop'])} (-{c['stop_pct']:.1f}%) "
                     f"| {fmt(c['t'][0])} ({src_short(c['t'][1])}) | **{c['t'][2]:.1f}R** |")
    groups = {}
    for c in cands:
        groups.setdefault(c["cat"], []).append(c["name"])
    same = {k: list(dict.fromkeys(v)) for k, v in groups.items() if len(set(v)) >= 2}
    notes = []
    if same:
        notes.append("**同板块只算一份风险**:" + " ｜ ".join(f"{k} {' / '.join(v)}" for k, v in same.items()))
    if old:
        notes.append(f"K线超过 {OLD_BAR_DAYS} 天未更新(已剔除):{', '.join(old)}")
    if meta.get("errors"):
        notes.append(f"导出失败:{', '.join(meta['errors'])}")
    notes.append("说明:只列量级关口支撑(单一有效数字整数价) · 距离 = 现价到支撑的 ATR 倍数 · 👀 = 1.5~2 ATR 观察区 · 入场 = 支撑+0.1ATR · 现价高于入场 >10% 不列 · "
                 "止损 = 支撑-0.5ATR(多次测试的支撑 -0.8ATR) · 目标括号 = 阻力来源:MA=均线 · 前高=前波段高点 · "
                 "20日高 · 密集=近120日成交密集区 · 整档/量级关口=整数价")
    L += ["", "---"]
    for n in notes:
        L += ["", f"> {n}"]
    print("\n".join(L))


if __name__ == "__main__":
    main()
