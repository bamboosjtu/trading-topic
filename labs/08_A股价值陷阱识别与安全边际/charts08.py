"""只读取试验表绘图。图中两种样本口径分别以百分比和实际笔数表示。"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

INK = "#123542"
SLATE = "#526c78"
FINE = "#d9e5e5"
MINT = "#087d70"
ORANGE = "#bd552f"
GOLD = "#966221"
BLUE = "#4c6d96"


def board(title, note, foot, height=7.3):
    fig = plt.figure(figsize=(13, height), facecolor="#ffffff")
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.add_patch(Rectangle((0.039, 0.911), 0.005, 0.040, fc=MINT))
    ax.text(0.056, 0.932, title, ha="left", va="center", fontsize=19, color=INK, weight="bold")
    ax.text(0.04, 0.862, note, ha="left", va="center", color=SLATE, fontsize=11.3)
    ax.text(0.04, 0.043, foot, ha="left", va="center", color=SLATE, fontsize=10)
    return fig, ax


def put(ax, x, y, s, color=INK, size=10.7, align="left", bold=False):
    ax.text(x, y, s, color=color, ha=align, va="center", fontsize=size, weight="bold" if bold else "normal")


def save(fig, path):
    fig.savefig(path, dpi=136)
    plt.close(fig)


def overview(t, path):
    f = t["summary"].query("month==9").set_index(["cut", "years", "rule"])
    fig, ax = board(
        "加上价值陷阱筛选，重亏减少了多少？",
        "每年 9 月入场，各批次等权。低 PB 对照与筛后组合逐年匹配行业及各行业持股家数。",
        "严重持续亏损要求到期损失至少 30%，且最后 12 个月逐月未回本。比例先在各年计算，再对入场年等权平均。",
        8,
    )
    for x, s, align in [
        (0.04, "门槛 / 持有期", "left"),
        (0.18, "选股方式", "left"),
        (0.364, "严重持续亏损率   ↓", "left"),
        (0.662, "平均年化含息收益   ↑", "left"),
        (0.963, "重亏 / 持仓", "right"),
    ]:
        put(ax, x, 0.785, s, SLATE, 10.6, align, True)
    for j, (c, h) in enumerate([(20, 3), (30, 3), (20, 5), (30, 5)]):
        top = 0.754 - j * 0.163
        ax.plot([0.04, 0.962], [top, top], c=FINE, lw=0.9)
        put(ax, 0.04, top - 0.080, f"{c}%   /   {h} 年", INK, 12, bold=True)
        for i, (k, label, color) in enumerate(
            [("base", "原安全边际", "#879eaa"), ("keep", "筛后组合", MINT), ("pb", "同行低 PB", BLUE)]
        ):
            y = top - 0.035 - 0.046 * i
            r = f.loc[(c, h, k)]
            put(ax, 0.18, y, label, color if k != "base" else SLATE, 11, bold=k == "keep")
            for x, value, cap, width in [(0.364, r.risk, 0.05, 0.18), (0.662, r.annual, 0.10, 0.148)]:
                ax.add_patch(Rectangle((x, y - 0.008), width, 0.016, fc="#ebf1f1"))
                if value > 0:
                    ax.add_patch(Rectangle((x, y - 0.008), width * value / cap, 0.016, fc=color))
                put(ax, x + width + 0.061, y, f"{value:.2%}", INK, 10.1, "right", k == "keep")
            put(ax, 0.963, y, f"{int(r.cases)} / {int(r.positions)}", SLATE, 10.5, "right")
    save(fig, path)


def vintages(t, path):
    f = t["batches"].query("month==9").set_index(["cut", "years", "rule", "year"])
    fig, ax = board(
        "严重亏损集中在哪些入场年份？",
        "格内为筛前 → 筛后的严重持续亏损笔数。下方小字为筛后仍持有的公司数。横向按同一持有期阅读。",
        "2022、2023 年入场样本没有满 5 年。不同年份可能重复持有同一家公司，不能把格数视作独立市场周期。",
        6.7,
    )
    w = 0.085
    for j in range(9):
        put(ax, 0.207 + j * w + 0.039, 0.778, str(2015 + j), SLATE, 10.8, "center", True)
    for i, (c, h) in enumerate([(20, 3), (30, 3), (20, 5), (30, 5)]):
        y = 0.672 - 0.143 * i
        put(ax, 0.04, y, f"≥ {c}%    ·    {h} 年", INK, 11.5, bold=True)
        for j in range(9):
            yr = 2015 + j
            left = 0.207 + j * w
            if (c, h, "base", yr) in f.index:
                before = f.loc[(c, h, "base", yr)]
                after = f.loc[(c, h, "keep", yr)]
                n, m = int(before.count_risk), int(after.count_risk)
                fill, fg = ("#f8ded1", ORANGE) if m else (("#d8f1e9", MINT) if n else ("#f0f5f6", SLATE))
                line = f"{n} → {m}"
                note = f"留 {int(after.n)} 家"
            else:
                fill, fg, line, note = "#fbfbfb", "#788e99", "未满期", ""
            ax.add_patch(
                FancyBboxPatch(
                    (left, y - 0.061),
                    w - 0.008,
                    0.122,
                    boxstyle="round,pad=0.001,rounding_size=0.006",
                    facecolor=fill,
                    edgecolor=FINE,
                    lw=0.5,
                )
            )
            put(
                ax,
                left + 0.0385,
                y + 0.016 if note else y,
                line,
                fg,
                11.3 if note else 9.5,
                "center",
                bool(note),
            )
            if note:
                put(ax, left + 0.0385, y - 0.026, note, SLATE, 8.4, "center")
    for i, (title, fill) in enumerate(
        [("没有重亏", "#f0f5f6"), ("全部避开", "#d8f1e9"), ("仍有重亏", "#f8ded1")]
    ):
        x = 0.208 + i * 0.178
        ax.add_patch(Rectangle((x, 0.115), 0.015, 0.026, fc=fill))
        put(ax, x + 0.025, 0.128, title, SLATE, 10.4)
    save(fig, path)


def cross_check(t, path):
    b = t["summary"].set_index(["month", "years", "cut", "rule"])
    fig, ax = board(
        "改变入场月份，三年和五年的结论一样吗？",
        "每个格子都比较筛后与原安全边际组合。上半为严重持续亏损率之差，下半为年化收益之差，单位均为百分点。",
        "红色表示筛后结果变差，绿色表示改善。5 月和 9 月样本观察到 2026 年，11 月最后一个完整到期月为 2025 年。",
        7.3,
    )
    for j, (h, c) in enumerate([(3, 20), (3, 30), (5, 20), (5, 30)]):
        put(ax, 0.327 + j * 0.179, 0.783, f"{h} 年   /   {c}%", INK, 11.6, "center", True)
    for section, key in enumerate(["risk", "annual"]):
        top = 0.70 - 0.331 * section
        put(ax, 0.04, top - 0.09, ["重亏率差", "年化差"][section], INK, 12, bold=True)
        for row, m in enumerate([5, 9, 11]):
            y = top - row * 0.09
            put(ax, 0.196, y, f"{m} 月", SLATE, 11, "right")
            for j, (h, c) in enumerate([(3, 20), (3, 30), (5, 20), (5, 30)]):
                x = 0.327 + j * 0.179
                delta = 100 * (b.at[(m, h, c, "keep"), key] - b.at[(m, h, c, "base"), key])
                good = delta < 0 if key == "risk" else delta > 0
                shade, ink = ("#d8f1ea", MINT) if good else ("#fbe1d5", ORANGE)
                if abs(delta) < 1e-9:
                    shade, ink = "#f0f5f6", SLATE
                ax.add_patch(Rectangle((x - 0.085, y - 0.038), 0.17, 0.076, fc=shade))
                put(ax, x, y, f"{delta:+.2f}" if abs(delta) > 1e-9 else "持平", ink, 12, "center", True)
    save(fig, path)


def render(t, directory):
    directory.mkdir(parents=True, exist_ok=True)
    with plt.rc_context(
        {
            "font.family": "sans-serif",
            "font.sans-serif": [
                "Microsoft YaHei",
                "Noto Sans CJK SC",
                "PingFang SC",
                "SimHei",
                "DejaVu Sans",
            ],
            "axes.unicode_minus": False,
        }
    ):
        overview(t, directory / "01_cost.png")
        vintages(t, directory / "02_vintages.png")
        cross_check(t, directory / "03_months.png")
