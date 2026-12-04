"""Regenerate the December 3 benchmark figures from recorded JSON samples.

Uses only the Python standard library. Does not connect to MariaDB.
"""

import json
from pathlib import Path
from statistics import median
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/temporal_benchmark_20261203T183350Z_a9c17d.json"
OUT = ROOT / "docs/figures"
COLORS = ("#667085", "#B45309", "#087E83")
CONFIGS = ("ordinary", "versioned", "partitioned")
LABELS = ("Ordinary", "Versioned", "Partitioned")


def text(x, y, value, size=15, color="#253549", weight="normal"):
    return (f'<text x="{x}" y="{y}" font-size="{size}" '
            f'fill="{color}" font-weight="{weight}">'
            f'{escape(str(value))}</text>')


def figure(filename, title, subtitle, panels, footer):
    height = 145 + 166 * len(panels)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" '
             f'viewBox="0 0 920 {height}" role="img" '
             f'font-family="Arial, sans-serif">',
             f'<title>{escape(title)}</title>',
             f'<rect width="920" height="{height}" fill="#FFFFFF"/>',
             text(28, 34, title, 23, weight="bold"),
             text(28, 59, subtitle, 14)]
    for i, (heading, values, unit) in enumerate(panels):
        top = 88 + 166 * i
        parts.append(text(28, top, heading, 17, weight="bold"))
        max_value = max(max(samples) for _, _, samples in values) * 1.10
        for k, (label, color, samples) in enumerate(values):
            y = top + 16 + k * 35
            value = median(samples)
            scale = 520 / max_value
            width = value * scale
            parts.extend([text(28, y + 17, label),
                          f'<rect x="160" y="{y}" width="{width:.3f}" '
                          f'height="22" rx="3" fill="{color}"/>',
                          text(700, y + 17, f"{value:.3f} {unit}", 15)])
            # Dark dots show the individual trial summaries (not error bars).
            for sample in samples:
                x = 160 + sample * scale
                parts.append(f'<circle cx="{x:.3f}" cy="{y+11}" r="4" '
                             'fill="#182B3A" stroke="white" stroke-width="1"/>')
        parts.append(f'<path d="M 160 {top+122} H 680" '
                     'stroke="#D5DBE2" stroke-width="1"/>')
        parts.append(text(160, top+140, "0", 12))
    parts.extend([text(28, height-28, footer, 13), '</svg>'])
    (OUT / filename).write_text("\n".join(parts) + "\n", encoding="utf-8")


def main():
    trials = json.loads(SOURCE.read_text(encoding="utf-8"))["trials"]
    if len(trials) != 3:
        raise ValueError("Expected the three recorded full trials")
    OUT.mkdir(parents=True, exist_ok=True)

    def series(operation, configs=CONFIGS):
        result = []
        for config in configs:
            index = CONFIGS.index(config)
            if operation == "update":
                values = [median(t["committed_update_ms"][config]["samples_ms"])
                          for t in trials]
            else:
                values = [median(t["query_ms"][f"{config}/{operation}"]["samples_ms"])
                          for t in trials]
            result.append((LABELS[index], COLORS[index], values))
        return result

    figure("current-and-update.svg", "Current reads and committed updates",
           "10,000 current rows; 110,000 versions per versioned table; MariaDB 11.8.10",
           [("Current aggregate scan", series("current_scan"), "ms"),
            ("Committed update of 10,000 rows", series("update"), "ms")],
           "Bars: median of trial medians. Dots: three individual trial medians. Lower is faster.")
    figure("history-and-storage.svg", "Historical reads and storage trade-offs",
           "Same three trial builds; ordinary InnoDB has no automatic historical lookup",
           [("Full-history aggregate scan", series("history_scan", CONFIGS[1:]), "ms"),
            ("Initial-state AS OF scan", series("initial_asof_scan", CONFIGS[1:]), "ms"),
            ("Allocated data/index metadata estimate",
             [(label, color, [sum(r[2]+r[3] for r in t["storage_estimates"][config]) / 1048576
                              for t in trials])
              for config, label, color in zip(CONFIGS, LABELS, COLORS)], "MiB")],
           "Bars: medians across trials. Dots: individual trial values. Storage is an engine estimate.")
    print("Wrote both figures to docs/figures/")


if __name__ == "__main__":
    main()
