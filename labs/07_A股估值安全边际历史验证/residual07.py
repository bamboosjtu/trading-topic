"""普通股剩余收益模型。估值函数不接收股价、历史倍数或市值。金额按每股人民币计。"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

ERP = 0.060
OTHER_YIELD = 0.03
TAX = 0.25


@dataclass(frozen=True)
class Style:
    premium: float  # 相对共同股票风险溢价的附加要求
    latest: float  # 最近十二个月的权重
    retention: float  # 正利润中可投入再投资的最高比例
    persistence: float  # 终局保留的常态超额 ROE 占比
    demand: float  # 销量变化对利润的弹性
    input: float  # 未传导投入成本占收入的有效暴露
    output: float  # 出厂价变动的有效暴露


STYLES = {
    "消费": Style(0.005, 0.45, 0.35, 0.40, 1.2, 0.08, 0.12),
    "制造": Style(0.012, 0.45, 0.50, 0.25, 1.5, 0.12, 0.15),
    "成长": Style(0.022, 0.50, 0.65, 0.30, 1.7, 0.08, 0.11),
    "周期": Style(0.020, 0.25, 0.40, 0.12, 1.9, 0.16, 0.22),
    "公用": Style(0.002, 0.40, 0.40, 0.28, 1.0, 0.10, 0.16),
    "银行": Style(0.010, 0.45, 0.55, 0.25, 1.0, 0.00, 0.00),
    "非银": Style(0.020, 0.35, 0.50, 0.16, 1.2, 0.00, 0.00),
    "地产": Style(0.035, 0.25, 0.30, 0.10, 2.0, 0.12, 0.00),
}


@dataclass(frozen=True)
class Route:
    model: str
    downstream: str
    upstream: str
    output: str


# 冻结模型方程与参数。历史行业只有一级时，用当时的一级标签选择一条传导路径。
ROUTES = {}


def bind(industry, style, demand, cost, price):
    for name in industry.split():
        if name in ROUTES or style not in STYLES:
            raise ValueError("重复或无效行业")
        ROUTES[name] = Route(style, demand, cost, price)


bind("银行", "银行", "贷款余额", "回购利率", "")
bind("非银金融", "非银", "广义货币", "回购利率", "")
bind("房地产", "地产", "商品房销量 房企资金", "建材购进", "")
bind("电力设备", "制造", "电气产出 设备产出", "有色购进 黑色购进", "设备出厂")
bind("电子", "成长", "电子产出 集成电路", "化工购进 零件购进", "电子出厂")
bind("通信", "成长", "电子产出 出口订单", "零件购进 有色购进", "电子出厂")
bind("计算机 传媒", "成长", "商品零售 广义货币", "", "")
bind("医药生物", "成长", "医药零售", "化工购进", "医药出厂")
bind("有色金属", "周期", "电气产出 汽车产出 有色产量", "能源购进 有色开采", "有色出厂")
bind("基础化工", "周期", "制造产出 汽车产出", "能源购进 化工购进", "化工出厂")
bind("钢铁", "周期", "汽车产出 开工面积", "黑色购进 能源购进", "钢铁出厂")
bind("煤炭", "周期", "发电量 钢材产量", "零件购进", "煤炭出厂")
bind("石油石化", "周期", "工业产出", "油气出厂", "燃料出厂")
bind("公用事业", "公用", "工业产出 发电量", "煤炭出厂", "电力出厂")
bind("交通运输", "公用", "工业产出 商品零售", "燃料出厂", "")
bind("环保", "公用", "工业产出", "总体购进", "")
bind("食品饮料", "消费", "食品零售 餐饮收入", "农副购进", "食品出厂")
bind("农林牧渔", "周期", "食品零售 食品产出", "农副购进", "食品出厂")
bind("家用电器", "制造", "家电零售 竣工面积", "有色购进 黑色购进", "耐用消费")
bind("汽车", "制造", "汽车零售 新能源车", "黑色购进 有色购进", "汽车出厂")
bind("机械设备", "制造", "设备产出 专用设备", "黑色购进 零件购进", "设备出厂")
bind("国防军工", "制造", "运输设备", "有色购进 零件购进", "")
bind("建筑材料", "周期", "水泥产量 开工面积", "能源购进", "建材出厂")
bind("建筑装饰", "制造", "开工面积 竣工面积", "建材购进 黑色购进", "")
bind("纺织服饰 美容护理 商贸零售 社会服务", "消费", "商品零售 餐饮收入", "生活资料", "")
bind("轻工制造", "制造", "家具零售 竣工面积", "有色购进 零件购进", "耐用消费")
bind("综合", "制造", "工业产出", "总体购进", "总体出厂")


SCENARIOS = ("悲观", "中性", "乐观")
FEATURES = ("下游需求", "上游成本", "售价", "宏观", "政策", "资金占用")
FULL = frozenset(FEATURES)


@dataclass(frozen=True)
class Business:
    book: float
    normal: float
    recent: float
    dispersion: float
    turnover: float
    loan_ratio: float
    pressure: float
    cash_slip: float
    weak_cash: bool
    borrowing: float
    route: Route


@dataclass(frozen=True)
class PathValue:
    value: float
    ddm: float
    residual: float
    continuation: float
    terminal_weight: float
    rows: tuple


def discounted(book, returns, cost, retention, terminal_roe, growth, reinvest_limit=0.12):
    """干净盈余恒等式下分别做剩余收益折现与分配折现。期末支付，末期不重复计账面值。"""
    path = tuple(returns)
    if (
        not path
        or not all(
            math.isfinite(x) for x in [book, *path, cost, retention, terminal_roe, growth, reinvest_limit]
        )
        or book <= 0
        or min(path) <= -1
        or not 0 <= retention <= 1
        or not 0 <= growth < cost
        or terminal_roe <= growth
        or reinvest_limit < 0
    ):
        raise ValueError("权益、年度回报、留存率或终值条件不成立")
    capital, ri, paid = book, 0.0, 0.0
    rows = []
    for year, r in enumerate(path, 1):
        factor = (1 + cost) ** year
        profit = capital * r
        # 盈利为负时不分配，损失全额冲减权益。正利润再投资受留存率和账面增长双约束。
        dividend = max(profit, 0.0) - min(max(profit, 0.0) * retention, capital * reinvest_limit)
        extra = profit - cost * capital
        close = capital + profit - dividend
        rows.append(
            {
                "year": year,
                "opening": capital,
                "roe": r,
                "profit": profit,
                "retained": profit - dividend,
                "dividend": dividend,
                "closing": close,
                "residual": extra,
                "discounted": extra / factor,
            }
        )
        ri += extra / factor
        paid += dividend / factor
        capital = close
    factor = (1 + cost) ** len(path)
    tail = capital * (terminal_roe - cost) / (cost - growth) / factor
    future = capital * (terminal_roe - growth) / (cost - growth) / factor
    intrinsic = book + ri + tail
    ddm = paid + future
    if intrinsic <= 0 or not math.isclose(intrinsic, ddm, abs_tol=1e-8, rel_tol=1e-10):
        raise ArithmeticError("剩余收益与分配折现不一致")
    return PathValue(intrinsic, ddm, ri, tail, future / intrinsic, tuple(rows))


def average_change(deltas, fields):
    if not fields:
        return 0.0
    v = [deltas[k] for k in fields.split() if math.isfinite(deltas[k])]
    if not v:
        return 0.0
    if not np.isfinite(v).all():
        raise ValueError("产业链指标缺失")
    return sum(v) / len(v)


def bound(x, lo, hi):
    return min(max(float(x), lo), hi)


def hurdle(style, rate, borrowing=0.0):
    return rate + ERP + style.premium + (0.005 if borrowing > 0.7 else 0.0)


def channels(business, deltas, scenario, enabled=FULL):
    """将产业链与宏观读数折到第一年 ROE 的绝对变化，输入 delta 为百分点或指数点。"""
    if scenario not in SCENARIOS or set(enabled) - FULL:
        raise ValueError("未知情景或通道")
    i = SCENARIOS.index(scenario)
    sign = i - 1
    b = business
    route = b.route
    style = STYLES[route.model]
    demand = average_change(deltas, route.downstream)
    input_cost = average_change(deltas, route.upstream)
    output_price = average_change(deltas, route.output)
    scale = bound(b.turnover, 0.0, 4.0)
    volume = bound(abs(b.normal), 0.04, 0.30) * style.demand
    adjustments = dict.fromkeys(FEATURES, 0.0)
    if route.downstream:
        adjustments["下游需求"] = volume * bound(0.40 * demand + sign * 3, -8, 8) / 100
    if route.upstream == "回购利率":
        # 只让回购利率的 1/4 传给资金成本，用贷款账面净额刻画规模。
        scale_fund = bound(b.loan_ratio, 0, 15) if route.model == "银行" else 1.0
        adjustments["上游成本"] = (
            -scale_fund * bound(input_cost * 0.25 - sign * 0.10, -0.35, 0.35) * (1 - TAX) / 100
        )
    elif route.upstream:
        adjustments["上游成本"] = -scale * style.input * bound(input_cost - sign * 3, -8, 8) * (1 - TAX) / 100
    if route.output:
        adjustments["售价"] = scale * style.output * bound(output_price + sign * 2, -8, 8) * (1 - TAX) / 100
    orders = deltas["新订单"] - deltas["产成品库存"]
    liquidity = 0.0 if "广义货币" in route.downstream else deltas["广义货币"]
    macro = 0.4 * orders + 0.3 * liquidity + 0.3 * deltas["采购经理"]
    if route.model == "银行":
        adjustments["宏观"] = (
            bound(b.loan_ratio, 0, 15)
            * bound(0.025 * macro + (-0.15, 0, 0.05)[i], -0.30, 0.15)
            * (1 - TAX)
            / 100
        )
    else:
        adjustments["宏观"] = volume * bound(0.5 * macro + sign * 1.5, -4, 4) / 100
    # 原模型中性政策增量为零，原样保留。不把基准日之后才出台的具体政策交给历史模型。
    if route.model not in ("银行", "非银"):
        # 只对资金占用恶化做折价。扩张性支出不能机械视为永久亏损。
        cash = min(0.005, max(b.pressure, 0) * 0.03 + max(-b.cash_slip, 0) * 0.02 + 0.001 * int(b.weak_cash))
        adjustments["资金占用"] = -scale * cash * (1 - 0.25 * sign)
    return {k: bound(v, -0.04, 0.04) if k in enabled else 0.0 for k, v in adjustments.items()}


def value(
    b,
    deltas,
    rate,
    scenario="中性",
    *,
    enabled=FULL,
    shift=0.0,
    growth_shift=0.0,
    persistence=None,
    required=None,
):
    """10 年显式路径。短期信号三年内消退，常态回报随后向稳态收敛。"""
    if not 0 <= rate < 0.12:
        raise ValueError("无风险利率须为小数年率")
    sign = SCENARIOS.index(scenario) - 1
    style = STYLES[b.route.model]
    if not np.isfinite([b.normal, b.recent, b.dispersion, b.book, b.turnover]).all():
        raise ValueError("估值基础数据缺失")
    base_cost = hurdle(style, rate, b.borrowing)
    cost = base_cost - sign * 0.015 + shift if required is None else required
    uncertainty = bound(0.35 * b.dispersion, 0.015, 0.05)
    norm = bound(b.normal + sign * uncertainty, 0.005, 0.40)
    current = bound(b.recent, -0.35, 0.60)
    first = (1 - style.latest) * norm + style.latest * current if current > 0 else current
    parts = channels(b, deltas, scenario, enabled)
    shock = bound(sum(parts.values()), -0.08, 0.08)
    initial = bound(first + shock, -0.45, 0.60)
    strength = style.persistence if persistence is None else persistence
    if not 0 <= strength <= 1:
        raise ValueError("持续系数非法")
    # 稳态锚固定在参照资本成本。单独改变折现率时不同时改变盈利。
    steady = max(0.018, base_cost + bound(strength * (norm - base_cost), -0.05, 0.045))
    g = min(0.02 + sign * 0.005 + growth_shift, 0.50 * steady)
    path = [norm + (initial - norm) * f for f in (1.0, 0.60, 0.25)]
    path += [norm + (steady - norm) * i / 7 for i in range(7)]
    out = discounted(b.book, path, cost, style.retention, steady, g)
    return dict(
        value=out.value,
        ddm=out.ddm,
        pv_residual=out.residual,
        pv_end=out.continuation,
        terminal_weight=out.terminal_weight,
        cost=cost,
        earnings_start=first,
        first_roe=initial,
        norm=norm,
        steady=steady,
        growth=g,
        shock=shock,
        uncertainty=uncertainty,
        **parts,
    ), out.rows
