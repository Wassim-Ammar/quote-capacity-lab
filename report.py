"""Build a self-contained SVG dashboard from bench.py output."""
import json
import sys
from pathlib import Path


def render(data, out):
    rows = data["results"]
    budget = data["budget"]
    scale = 305 / max(budget["p95_ms"], *(row["p95"] for row in rows))
    limit = 230 + scale * budget["p95_ms"]
    height = 160 + len(rows) * 48
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 {height}" role="img">',
             '<title>Quote capacity by downstream slots and concurrent clients</title>',
             '<rect width="100%" height="100%" fill="#101d31" rx="12"/>',
             '<g font-family="sans-serif" font-size="15" fill="#eef4fa">']

    def label(x, y, value, size=15, color="#eef4fa"):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}">{value}</text>')

    label(26, 40, "Quote service  /  load test", 25)
    label(26, 68, f'Service delay {data["delay_ms"]} ms    ·    admission timeout {data["timeout_ms"]} ms'
          f'    ·    p95 budget {budget["p95_ms"]} ms    ·    error budget {budget["error_pct"]}%', 15, "#b9cbdf")
    for x, name in [(26, "SLOTS"), (112, "CLIENTS"), (230, "P95 LATENCY"), (610, "OK / SEC"), (716, "HTTP 503"), (820, "GATE")]:
        label(x, 110, name, 13, "#a5bed9")
    for i, row in enumerate(rows):
        y = 148 + 48 * i
        color = "#52dec2" if row["passed"] else "#ffac78"
        width = scale * row["p95"]
        label(26, y, row["slots"], 17)
        label(112, y, row["clients"], 17)
        parts.append(f'<rect x="230" y="{y-14}" width="{width}" height="16" rx="3" fill="{color}"/>')
        label(239 + width, y, f'{row["p95"]} ms')
        label(610, y, row["goodput"])
        label(716, y, f'{row["rejected"]}/{row["requests"]}')
        label(820, y, "PASS" if row["passed"] else "FAIL", 15, color)
    parts.append(f'<path d="M{limit} 118 V{height-33}" stroke="#f2f7ff" stroke-dasharray="4 4"/>')
    parts.append("</g></svg>")
    (out / "dashboard.svg").write_text("\n".join(parts) + "\n")


if __name__ == "__main__":
    source = Path(sys.argv[1])
    render(json.loads(source.read_text()), source.parent)
