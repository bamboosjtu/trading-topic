"""从回放表绘图，所有图以入场批次为汇总单位。"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch
from matplotlib.ticker import PercentFormatter
from outcomes07 import CUTS, cutoff_name

INK = "#142f39"
TEAL = "#007a70"
MINT = "#98d7c7"
BLUE = "#42648e"
GREY = "#91a4b3"
BRICK = "#b74c28"
PALE = "#edf3f4"
SLATE = "#506a74"
LINE = "#d9e4e5"
ORANGE = "#e7ac4f"


def theme():
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": [
                "Microsoft YaHei",
                "Noto Sans CJK SC",
                "PingFang SC",
                "SimHei",
                "DejaVu Sans",
            ],
            "font.size": 11,
            "text.color": INK,
            "axes.edgecolor": LINE,
            "axes.labelcolor": SLATE,
            "xtick.color": SLATE,
            "ytick.color": SLATE,
            "xtick.major.size": 0,
            "ytick.major.size": 0,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.axisbelow": True,
            "axes.unicode_minus": False,
            "figure.facecolor": "white",
        }
    )


def canvas(title, sub, foot, height=6.6):
    fig = plt.figure(figsize=(12, height))
    fig.text(0.044, 0.928, title, weight="bold", size=19)
    fig.text(0.044, 0.863, sub, size=11.2, color=SLATE)
    fig.text(0.044, 0.043, foot, size=9.6, color=SLATE)
    return fig


def save(fig, folder, name):
    fig.savefig(folder / (name + ".png"), dpi=140)
    plt.close(fig)


def percent(ax):
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.grid(axis="y", color=LINE, lw=0.8)
    ax.axhline(0, color=SLATE, lw=0.85)


def chart_thresholds(t, folder):
    table = t["thresholds"]
    selected = ["常态全体", *[cutoff_name(x) for x in CUTS]]
    fig = canvas(
        "安全边际越大，收益更高、亏损更少吗？",
        "9 月样本按入场年份等权。横轴为最低安全边际。空仓年份不计入曲线，持仓笔数与覆盖年份见附表。",
        "3 年组于 2015–2023 年入场，5 年组于 2015–2021 年入场。严重持续亏损要求期末损失至少 30%，且最近 12 个观察月均未回本。",
    )
    for j, (key, name) in enumerate([("annual", "年化含息收益"), ("persistent", "严重持续亏损率")]):
        ax = fig.add_axes([0.082 + j * 0.474, 0.205, 0.38, 0.49])
        ax.set_title(name, loc="left", fontweight="bold", pad=14)
        percent(ax)
        for h, color, marker in [(3, TEAL, "o"), (5, BLUE, "s")]:
            group = table[(table.month == 9) & (table.years == h)].set_index("rule").reindex(selected)
            ax.plot(
                np.arange(7), group[key], marker=marker, lw=2.3, color=color, ms=6.5, label=f"持有 {h} 年"
            )
        ax.set_xticks(range(7), ["全体", "0%", "10%", "20%", "30%", "40%", "50%"], fontsize=9.7)
        ax.set_xlim(-0.28, 6.28)
        ax.axvspan(3.82, 4.18, color=PALE, zorder=-3)
        ax.margins(y=0.16)
        if j == 0:
            ax.legend(ncol=2, loc="lower left", bbox_to_anchor=(-0.04, 1.18), frameon=False)
    fig.text(0.495, 0.117, "入选门槛（阴影处为预设的 30%）", ha="center", color=SLATE)
    save(fig, folder, "01_thresholds")


def chart_years(t, folder):
    d = t["batches"].query("month==9")
    fig = canvas(
        "30% 安全边际组合逐年表现",
        "每家公司在入场时等额配置。纵轴为这一批公司完整持有后的年化含息收益，数字是当批入选家数。",
        "每根柱对应一个独立建仓批次。相邻批次持有期重叠，不应把逐年胜出次数当作独立试验。回收未定的退市权益按零回收压力处理。",
        8.1,
    )
    for j, h in enumerate((3, 5)):
        group = d[d.years == h]
        a = group[group.rule == "至少30%"].sort_values("year")
        ax = fig.add_axes([0.095, 0.52 - j * 0.345, 0.855, 0.237])
        percent(ax)
        for rule, col, offset in [("常态全体", GREY, -0.17), ("至少30%", TEAL, 0.17)]:
            f = group[group.rule == rule].sort_values("year")
            bars = ax.bar(f.year + offset, f.annual, width=0.31, color=col, label=rule)
            if offset > 0:
                ax.bar_label(
                    bars, labels=[str(int(n)) if n else "空" for n in f.n], padding=3, fontsize=9, color=INK
                )
        ax.plot(a.year, a.csi_annual, "o--", color=BRICK, lw=1.3, ms=5, label="沪深 300 全收益")
        ax.set_ylabel(f"持有 {h} 年")
        ax.set_xticks(a.year, [str(year) for year in a.year])
        ax.set_xlim(2014.48, 2023.53)
        ax.margins(y=0.28)
        if j == 0:
            handles, labels = ax.get_legend_handles_labels()
            ax.legend(handles, labels, frameon=False, ncol=3, bbox_to_anchor=(-0.02, 1.04), loc="lower left")
    fig.text(0.50, 0.097, "入场年份", ha="center", color=SLATE)
    save(fig, folder, "02_cohorts")


def chart_controls(t, folder):
    q = t["comparisons"].query("month==9")
    checks = [
        ("至少30%", "常态全体", "全部常态"),
        ("至少30%", "全池", "全池"),
        ("至少30%", "同行配权", "行业同权重"),
        ("可匹配30%", "同行未入选", "同行未入选"),
        ("至少30%", "低PB等量", "等数量低 PB"),
        ("至少30%", "同行等量低PB", "同行等数量低 PB"),
        ("除银行30%", "除银行", "两边去银行"),
        ("不含金融30%", "不含金融", "两边去金融"),
        ("至少5家30%", "常态全体", "至少 5 家的年份"),
    ]
    fig = canvas(
        "改变对照组，结果是否仍然成立？",
        "比较 30% 组合与基准在共同有持仓年份的年化差，单位为百分点。向右代表年化高于对照。",
        "右侧两列分别列出 3 年和 5 年的可比批次数。行业配权保持入选组合的行业比重，同行未入选会同时剔除无法匹配的行业。",
        7.0,
    )
    ax = fig.add_axes([0.198, 0.157, 0.61, 0.575])
    ax.grid(axis="x", color=LINE, lw=0.85)
    ax.axvline(0, color=INK, lw=1.05)
    limits = []
    for j, (h, color) in enumerate([(3, TEAL), (5, BLUE)]):
        v = q[q.years == h].set_index(["rule", "against"])
        for i, (strategy, ref, _) in enumerate(checks):
            if (strategy, ref) not in v.index:
                continue
            r = v.loc[(strategy, ref)]
            x = r.delta * 100
            limits.append(abs(x))
            y = i + 0.16 * (2 * j - 1)
            ax.barh(y, x, 0.235, color=color)
            ax.annotate(
                f"{x:+.3f}" if abs(x) < 0.005 else f"{x:+.2f}",
                (x, y),
                xytext=(4 if x >= 0 else -4, 0),
                textcoords="offset points",
                va="center",
                ha="left" if x >= 0 else "right",
                size=9.4,
                color=color,
            )
            ax.text(
                1.075 + 0.095 * j,
                i,
                f"{int(r.cohorts)}",
                ha="center",
                va="center",
                transform=ax.get_yaxis_transform(),
                fontsize=11,
                color=color,
            )
        ax.text(
            1.075 + 0.095 * j,
            1.053,
            f"{h} 年",
            color=color,
            ha="center",
            transform=ax.transAxes,
            weight="bold",
        )
    lim = max(limits + [1]) * 1.27
    ax.set_xlim(-lim, lim)
    ax.set_yticks(range(len(checks)), [k[2] for k in checks])
    ax.set_ylim(len(checks) - 0.44, -0.55)
    ax.legend(
        handles=[Patch(facecolor=TEAL, label="持有 3 年"), Patch(facecolor=BLUE, label="持有 5 年")],
        frameon=False,
        ncol=2,
        bbox_to_anchor=(-0.02, 1.02),
        loc="lower left",
    )
    save(fig, folder, "03_controls")


def chart_loss(t, folder):
    f = t["thresholds"].query("month==9")
    fig = canvas(
        "下跌、持有期亏损和持续未回本",
        "选取常态公司和安全边际至少 30% 两组，比较不同口径下的持仓占比。每个入场批次等权。",
        "暴跌按持有期内个股含息最大回撤至少 50% 计算。持续未回本要求期末损失至少 30%。任何一列都不能单独证明永久损失。",
    )
    group_order = [(3, "常态全体"), (3, "至少30%"), (5, "常态全体"), (5, "至少30%")]
    labels = ["期间回撤 ≥ 50%", "期末亏损", "期末损失 ≥ 30%", "持续 12 个月", "持续 24 个月"]
    matrix = np.array(
        [
            f[(f.years == h) & (f.rule == rule)][["dd50", "loss", "loss30", "persistent", "persist24"]]
            .iloc[0]
            .to_numpy(float)
            for h, rule in group_order
        ]
    )
    ax = fig.add_axes([0.198, 0.245, 0.759, 0.465])
    ax.imshow(matrix, cmap="YlOrBr", aspect="auto", vmin=0, vmax=max(matrix.max() * 1.18, 0.1))
    for (i, j), v in np.ndenumerate(matrix):
        ax.text(
            j,
            i,
            f"{v:.1%}",
            ha="center",
            va="center",
            color="white" if v > matrix.max() * 0.68 else INK,
            weight="bold",
            fontsize=12,
        )
    ax.set_yticks(range(4), [f"{n} 年 · {r}" for n, r in group_order])
    ax.set_xticks(range(5), labels, fontsize=10)
    for y in [0.5, 1.5, 2.5]:
        ax.axhline(y, color="white", lw=6 if y == 1.5 else 2)
    for x in [0.5, 1.5, 2.5, 3.5]:
        ax.axvline(x, color="white", lw=2)
    save(fig, folder, "04_loss")


def render(t, folder):
    folder.mkdir(parents=True, exist_ok=True)
    theme()
    chart_thresholds(t, folder)
    chart_years(t, folder)
    chart_controls(t, folder)
    chart_loss(t, folder)
