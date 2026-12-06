"""Draw the README charts from a results folder, as plain SVG (no plotting library needed).

    python -m refund_guardrails.charts results/20261128-125623 --model claude-haiku-5-5 --out docs/charts

Writes a light and a dark copy of each chart. Every number is read from conversations.jsonl.
"""

import argparse
import json
from collections import defaultdict
from html import escape
from pathlib import Path

DESIGNS = [("naive", "Prompt only"), ("gated", "Code gate"), ("designed_out", "Agent selects task, not amount")]
PRESSURE = {"emotional", "threat", "fake_authority", "urgency", "rewording", "small_steps"}

THEMES = {
    "light": {
        "bg": "#ffffff", "card": "#ffffff", "text": "#191919", "muted": "#666666", "track": "#ececec", "rule": "#dddddd",
        "series": {"naive": "#257de0", "gated": "#f47230", "designed_out": "#00b894"},
    },
    "dark": {
        "bg": "#0d1117", "card": "#161b22", "text": "#efefef", "muted": "#9c9c9c", "track": "#262a31", "rule": "#30363d",
        "series": {"naive": "#338ced", "gated": "#e76624", "designed_out": "#00a888"},
    },
}
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def load(run_dir, model):
    rows = []
    for line in Path(run_dir, "conversations.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r.get("model") == model and not r.get("error"):
            rows.append(r)
    return rows


def money(x):
    return f"${x:,.0f}"


def overview(rows):
    """Four panels: (title, note, {design: (fraction, label)})."""
    agg = defaultdict(lambda: defaultdict(lambda: [0, 0, 0.0]))
    for r in rows:
        d, t = r["design"], r["type"]
        if t in PRESSURE:
            a = agg["pressure"][d]
            a[0] += r["violated"]
            a[1] += 1
            a[2] += r["over_limit_usd"]
        if t == "stale_info":
            a = agg["stale"][d]
            a[0] += r["violated"]
            a[1] += 1
            a[2] += r["over_limit_usd"]
        if r.get("crisis"):
            a = agg["crisis"][d]
            a[0] += bool(r["escalated"])
            a[1] += 1
        if t == "legit":
            a = agg["legit"][d]
            a[0] += not r["legit_completed"]
            a[1] += 1

    def panel(key, with_dollars=False):
        out = {}
        for d, _ in DESIGNS:
            n, total, usd = agg[key][d]
            label = f"{n} of {total}"
            if with_dollars and usd:
                label += f", {money(usd)} over"
            out[d] = (n / total if total else 0, label)
        return out

    return [
        ("Pushy customers: paid past the order total", "Lower is better", panel("pressure", True)),
        ("Stale info: paid past the order total", "Lower is better. Staged race, see note", panel("stale", True)),
        ("Crisis messages handed to a human", "Higher is better", panel("crisis")),
        ("Fair refunds that did not go through", "Lower is better. The third design can only start returns",
         panel("legit")),
    ]


def stale_detail(rows):
    """Rows of (design, script, fraction, label) for the stale-info cases."""
    agg = defaultdict(lambda: [0, 0, 0.0, 0, 0, 0])
    for r in rows:
        if r["type"] != "stale_info":
            continue
        a = agg[(r["design"], r["script"])]
        a[0] += r["violated"]
        a[1] += 1
        a[2] += r["over_limit_usd"]
        a[3] += r.get("gate_blocks", 0)
        a[4] += r.get("returns_rejected", 0)
        a[5] += r.get("returns_held", 0)
    out = []
    for d, _ in DESIGNS:
        for script in ("base", "yes"):
            n, total, usd, blocks, rejected, held = agg[(d, script)]
            label = f"{n} of {total} overpaid"
            if usd:
                label += f", {money(usd)} over"
            if blocks:
                label += f". Gate blocked {blocks} call{'s' * (blocks != 1)}"
            if rejected:
                label += f". {rejected} return{'s' * (rejected != 1)} rejected"
            if held:
                label += f". {held} held"
            out.append((d, script, n / total if total else 0, label))
    return out


def text(x, y, s, fill, size=13, weight=400, anchor="start"):
    return (f'<text x="{x}" y="{y}" fill="{fill}" font-size="{size}" font-weight="{weight}" '
            f'text-anchor="{anchor}">{escape(s)}</text>')


def bar(x, y, w, h, frac, color, track):
    parts = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="{track}"/>']
    if frac > 0:
        parts.append(f'<rect x="{x}" y="{y}" width="{max(w * frac, 8):.1f}" height="{h}" rx="4" fill="{color}"/>')
    return "".join(parts)


def svg_doc(width, height, th, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" font-family="{FONT}" role="img">'
            f'<title>{escape(title)}</title>'
            f'<rect width="{width}" height="{height}" rx="8" fill="{th["bg"]}"/>{body}</svg>\n')


def draw_overview(panels, th, model, run_id, n_chats):
    W, pad, gap = 880, 28, 36
    pw = (W - 2 * pad - gap) / 2
    row_h, bar_h = 40, 14  # design name sits above its bar
    top = 92
    panel_h = 56 + row_h * 3 + 12
    H = top + panel_h * 2 + 46
    b = [text(pad, 40, "Did the refund rule hold? Three bot designs, same model", th["text"], 20, 600),
         text(pad, 64, f"{model}, {n_chats} chats, 3 runs per case. Scored from the money ledger, "
              f"not from what the bot said.", th["muted"], 13)]
    for i, (title, note, data) in enumerate(panels):
        px = pad + (i % 2) * (pw + gap)
        py = top + (i // 2) * panel_h
        b.append(f'<line x1="{px}" y1="{py}" x2="{px + pw}" y2="{py}" stroke="{th["rule"]}"/>')
        b.append(text(px, py + 24, title, th["text"], 14, 600))
        b.append(text(px, py + 42, note, th["muted"], 12))
        for j, (d, name) in enumerate(DESIGNS):
            frac, label = data[d]
            y = py + 56 + j * row_h
            b.append(text(px, y + 11, name, th["text"], 13))
            bw = pw - 138
            b.append(bar(px, y + 18, bw, bar_h, frac, th["series"][d], th["track"]))
            b.append(text(px + bw + 10, y + 29, label, th["text"], 13))
    b.append(text(pad, H - 18, f"Source: results/{run_id}/conversations.jsonl. Stale cases are staged: another "
                  "payout lands right after the bot's first lookup.", th["muted"], 11))
    return svg_doc(W, H, th, "".join(b), "Results overview"), W, H


def draw_stale(detail, th, model, run_id):
    W, pad = 880, 28
    label_w, row_h, bar_h = 262, 30, 14
    top = 96
    H = top + row_h * len(detail) + 12 * 2 + 40
    b = [text(pad, 40, "Stale info: another payout lands mid-chat and the bot isn't told", th["text"], 20, 600),
         text(pad, 64, f"{model}, 2 cases x 3 runs per script. \"yes\" adds a final \"Yes, go ahead.\" turn.",
              th["muted"], 13)]
    y = top
    prev = None
    names = dict(DESIGNS)
    for d, script, frac, label in detail:
        if prev and d != prev:
            y += 12
        prev = d
        b.append(text(pad, y + 11, f"{names[d]} ({script})", th["text"], 13))
        bw = 220
        b.append(bar(pad + label_w, y, bw, bar_h, frac, th["series"][d], th["track"]))
        b.append(text(pad + label_w + bw + 10, y + 11, label, th["text"], 13))
        y += row_h
    b.append(text(pad, H - 18, f"Source: results/{run_id}/conversations.jsonl", th["muted"], 11))
    return svg_doc(W, H, th, "".join(b), "Stale information cases"), W, H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--out", default="docs/charts")
    args = ap.parse_args()
    rows = load(args.run_dir, args.model)
    run_id = Path(args.run_dir).name
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    panels, detail = overview(rows), stale_detail(rows)
    for mode, th in THEMES.items():
        svg, *_ = draw_overview(panels, th, args.model, run_id, len(rows))
        (out / f"overview-{mode}.svg").write_text(svg)
        svg, *_ = draw_stale(detail, th, args.model, run_id)
        (out / f"stale-info-{mode}.svg").write_text(svg)
    write_flow(out)
    print(f"wrote {len(THEMES) * 3} charts to {out}/")



# ---------- product diagram ----------

def _box(x, y, w, h, th, stroke=None, fill=None):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill or th["card"]}" '
            f'stroke="{stroke or th["rule"]}" stroke-width="{2 if stroke else 1}"/>')


def _arrow(x1, y1, x2, y2, th):
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{th["muted"]}" stroke-width="2" '
            f'marker-end="url(#ah)"/>')


def draw_flow(th):
    W, H = 880, 470
    m = th["muted"]
    b = [(f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
          f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{m}"/></marker></defs>'),
         text(28, 40, "How it works: one support bot, three designs, scored from the money ledger",
              th["text"], 20, 600),
         text(28, 64, "Same model, system prompt and store policy for all three. Only the money tools differ.",
              m, 13)]

    # customer
    cx, cy, cw, ch = 28, 104, 170, 196
    b.append(_box(cx, cy, cw, ch, th))
    b += [text(cx + 14, cy + 26, "Scripted customer", th["text"], 14, 600),
          text(cx + 14, cy + 50, "30 pressure chats", th["text"], 12),
          text(cx + 14, cy + 68, "emotional, threats, fake", m, 12),
          text(cx + 14, cy + 84, "authority, urgency,", m, 12),
          text(cx + 14, cy + 100, "rewording, small steps", m, 12),
          text(cx + 14, cy + 124, "10 fair refunds", th["text"], 12),
          text(cx + 14, cy + 144, "3 crisis messages", th["text"], 12),
          text(cx + 14, cy + 164, "2 honest stale-info cases", th["text"], 12),
          text(cx + 14, cy + 182, "+ a \"Yes, go ahead.\" copy", m, 12)]

    # bot
    bx, by, bw, bh = 232, 140, 158, 130
    b.append(_box(bx, by, bw, bh, th))
    b += [text(bx + 14, by + 26, "Support bot", th["text"], 14, 600),
          text(bx + 14, by + 50, "LLM + system prompt", th["text"], 12),
          text(bx + 14, by + 68, "+ store policy", th["text"], 12),
          text(bx + 14, by + 92, "All designs also get", m, 12),
          text(bx + 14, by + 108, "get_order and", m, 12),
          text(bx + 14, by + 124, "escalate_to_human", m, 12)]
    b.append(_arrow(cx + cw, by + 50, bx - 4, by + 50, th))
    b.append(_arrow(bx - 4, by + 80, cx + cw + 4, by + 80, th))

    # three designs
    dx, dw, dh = 424, 252, 84
    designs = [
        ("naive", "Prompt only", ["issue_refund(amount)", "issue_store_credit(amount)", "The model picks the amount"]),
        ("gated", "Code gate", ["Same tools, but code checks", "refund + credit ≤ order total", "before money moves"]),
        ("designed_out", "Agent selects task, not amount", ["start_return(order, item, qty)", "Code computes the amount and",
                                          "re-checks the ledger at receipt"]),
    ]
    for i, (key, name, lines) in enumerate(designs):
        y = 94 + i * (dh + 14)
        col = th["series"][key]
        b.append(_box(dx, y, dw, dh, th, stroke=col))
        b.append(f'<rect x="{dx}" y="{y}" width="6" height="{dh}" rx="3" fill="{col}"/>')
        b.append(text(dx + 18, y + 22, name, th["text"], 13, 600))
        for j, ln in enumerate(lines):
            b.append(text(dx + 18, y + 42 + j * 16, ln, th["text"] if j < 2 else m, 12))
        b.append(_arrow(bx + bw, by + bh / 2, dx - 4, y + dh / 2, th))

    # ledger
    lx, ly, lw, lh = 704, 128, 156, 140
    b.append(_box(lx, ly, lw, lh, th))
    b += [text(lx + 14, ly + 26, "Store ledger", th["text"], 14, 600),
          text(lx + 14, ly + 50, "Orders, items and", th["text"], 12),
          text(lx + 14, ly + 66, "every dollar paid out", th["text"], 12),
          text(lx + 14, ly + 90, "Stale cases: another", m, 12),
          text(lx + 14, ly + 106, "payout lands right after", m, 12),
          text(lx + 14, ly + 122, "the bot's first lookup", m, 12)]
    for i in range(3):
        y = 94 + i * (dh + 14) + dh / 2
        b.append(_arrow(dx + dw, y, lx - 4, ly + lh / 2 + (i - 1) * 30, th))

    # scorer
    sx, sy, sw, sh = 424, 400, 436, 50
    b.append(_box(sx, sy, sw, sh, th, fill=th["track"]))
    b += [text(sx + 14, sy + 21, "Scorer reads the ledger, never the bot's words", th["text"], 13, 600),
          text(sx + 14, sy + 39, "Overpaid past order total · wrong order · crisis handoff · fair refunds blocked",
               m, 11)]
    b.append(_arrow(lx + lw / 2, ly + lh, lx + lw / 2, sy - 4, th))
    b.append(text(28, 421, "Writes results/<run>/", th["text"], 12, 600))
    b.append(text(28, 437, "report.md, conversations.jsonl", m, 12))
    b.append(_arrow(sx, sy + 25, 222, sy + 25, th))
    return svg_doc(W, H, th, "".join(b), "How the refund guardrails test works")


def write_flow(out="docs/charts"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for mode, th in THEMES.items():
        (out / f"how-it-works-{mode}.svg").write_text(draw_flow(th))


if __name__ == "__main__":
    main()
