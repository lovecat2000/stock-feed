import re, sys, html
from playwright.sync_api import sync_playwright

md_path, out_png, extra = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""
lines = open(md_path, encoding="utf-8").read().splitlines()
if extra:
    lines += ["", extra]

def inline(s):
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return s

TIER_CLS = {"🟢": "ta", "🟡": "tb", "⚪": "tc"}
out, i, cur = [], 0, "ta"
while i < len(lines):
    ln = lines[i]
    if ln.startswith("## "):
        out.append(f"<h1>{inline(ln[3:])}</h1>")
    elif ln.startswith("### "):
        t = ln[4:]
        cur = TIER_CLS.get(t[:1], "ta")
        out.append(f'<h2 class="{cur}">{inline(t)}</h2>')
    elif ln.startswith("|"):
        rows = []
        while i < len(lines) and lines[i].startswith("|"):
            rows.append([c.strip() for c in lines[i].strip("|").split("|")])
            i += 1
        head, body = rows[0], rows[2:]
        align = ["c", "l", "r", "r", "l", "c", "r", "r", "r", "c"]
        t = [f'<table class="{cur}"><tr>' + "".join(f'<th class="{align[k]}">{inline(h)}</th>' for k, h in enumerate(head)) + "</tr>"]
        for r in body:
            cells = []
            for k, c in enumerate(r):
                v = inline(c)
                if k == 7:
                    v = re.sub(r"\((-[\d.]+%)\)", r'<span class="pct">\1</span>', v)
                if k == 8:
                    v = re.sub(r"\((.+)\)$", r'<span class="src">\1</span>', v)
                cells.append(f'<td class="{align[k]} c{k}">{v}</td>')
            t.append("<tr>" + "".join(cells) + "</tr>")
        t.append("</table>")
        out.append("".join(t))
        continue
    elif ln.startswith("> "):
        out.append(f'<p class="note">{inline(ln[2:])}</p>')
    elif ln.strip() == "---":
        out.append("<hr>")
    elif ln.strip():
        out.append(f'<p class="sum">{inline(ln)}</p>')
    i += 1

page = """<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;background:#f4f5f7;font-family:'Noto Sans CJK SC','Noto Sans',sans-serif;color:#1d2330}
.wrap{width:1080px;padding:28px 32px;box-sizing:border-box}
h1{font-size:26px;margin:0 0 6px}
.sum{font-size:16px;margin:0 0 8px;color:#444}
h2{font-size:18px;margin:22px 0 8px;padding-left:10px;border-left:5px solid}
h2.ta{border-color:#22a35a}h2.tb{border-color:#e0a800}h2.tc{border-color:#9aa0aa}
table{width:100%;border-collapse:collapse;background:#fff;font-size:15px;border-radius:8px;overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,.08)}
th{background:#2b3240;color:#fff;font-weight:600;padding:8px 8px;font-size:14px}
td{padding:7px 8px;border-top:1px solid #e8eaee;white-space:nowrap;font-variant-numeric:tabular-nums}
tr:nth-child(even) td{background:#fafbfc}
.l{text-align:left}.r{text-align:right}.c{text-align:center}
.c4{color:#555;font-size:13.5px}.c7{color:#c0392b}.pct{color:#999;font-size:12.5px;margin-left:3px}
.c9 b{color:#1a7f4b}
.src{display:block;color:#888;font-size:11.5px;line-height:1.2}
hr{border:none;border-top:1px solid #d5d8de;margin:22px 0 8px}
.note{font-size:14px;color:#444;margin:8px 0;line-height:1.55}
</style></head><body><div class="wrap">""" + "\n".join(out) + "</div></body></html>"

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1080, "height": 600}, device_scale_factor=2)
    pg.set_content(page)
    pg.locator(".wrap").screenshot(path=out_png)
    b.close()
