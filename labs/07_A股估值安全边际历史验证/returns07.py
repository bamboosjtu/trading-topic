"""独立现金分配复算、复权交叉检查与公司行动接续。路径不反馈给历史信号。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from events07 import DIFFERENTIAL, OPTIONS, SWAPS, UNCERTAIN
from history07 import END

CUTOFF = pd.Timestamp(END)


def forward(array):
    """仅用于持仓估值。成交与信号均不调用前值填充。"""
    values = np.asarray(array, float)
    ok = np.isfinite(values) & (values > 0)
    pos = np.maximum.accumulate(np.where(ok, np.arange(len(values)), -1))
    return np.where(pos >= 0, values[pos], np.nan)


def ratio_on_quotes(vec, trade):
    filled = forward(np.where(trade, vec, np.nan))
    lagged = np.r_[np.nan, filled[:-1]]
    terms = np.ones(len(trade))
    ix = trade & np.isfinite(lagged) & np.isfinite(vec) & (vec > 0)
    terms[ix] = vec[ix] / lagged[ix]
    return terms


def distribution_factor(price, cash, bonus):
    if not np.isfinite([price, cash, bonus]).all() or price <= 0 or min(cash, bonus) < 0:
        raise ValueError("除息价格或分配比例不合法")
    return 1 + bonus + cash / price


def combine(primary, secondary, threshold=0.01):
    """两源数值不一致时保留冲突。以第一源为默认，只有缺值时才退回次源。"""
    present = np.isfinite(primary) & (primary > 0)
    other = np.isfinite(secondary) & (secondary > 0)
    both = present & other
    diff = np.zeros(len(primary), bool)
    diff[both] = np.abs(secondary[both] / primary[both] - 1) > threshold
    return np.where(present, primary, np.where(other, secondary, np.nan)), diff


@dataclass
class Path:
    close: np.ndarray
    real: np.ndarray
    sell: np.ndarray
    total: np.ndarray
    quoted: np.ndarray
    second: np.ndarray
    vendor: np.ndarray
    last_value: np.ndarray
    unclear: np.ndarray
    quality: np.ndarray
    paid: np.ndarray
    extra: np.ndarray
    rights_step: np.ndarray
    activity: np.ndarray
    secondary_ok: np.ndarray
    notes: list


def first_true(mask, start):
    pos = np.flatnonzero(mask[start:])
    return int(pos[0]) + start if len(pos) else None


def chain(story, other, at, ratio):
    """旧股一份转换为 ratio 份新股。首个可见新股收盘即按新股计价。"""
    if not (ratio > 0 and at > 0 and other.real[at] and np.isfinite(story.close[at - 1])):
        raise ValueError("换股生效日或换股比例错误")
    last = story.close[at - 1]
    for name in ["total", "quoted", "second", "vendor", "last_value"]:
        a, b = getattr(story, name), getattr(other, name)
        link = a[at - 1] / last * ratio * other.close[at]
        a[at:] = link * b[at:] / b[at]
    for name in [
        "close",
        "real",
        "sell",
        "unclear",
        "quality",
        "paid",
        "extra",
        "secondary_ok",
        "rights_step",
    ]:
        getattr(story, name)[at:] = getattr(other, name)[at:]
    # 换股当天按新股收盘价接续，不追认新股当天已经除权的认购权。
    story.rights_step[at] = 1.0
    story.activity[at] = "换股"
    return story


def apply_exit(story, at, cash=None):
    """未知回收的两条边界情景分开保存。无交易权不等于可在末次报价出售。"""
    if not 0 < at < len(story.close):
        raise ValueError("退出事件不在价格路径内")
    for name in ["total", "quoted", "second", "vendor", "last_value"]:
        arr = getattr(story, name)
        if cash is not None:
            value = arr[at - 1] * cash / story.close[at - 1]
        elif name == "last_value":
            value = arr[at - 1]
        else:
            value = 0.0
        arr[at:] = value
    story.unclear[at:] = cash is None
    story.real[at:] = False
    story.sell[at:] = False
    story.rights_step[at:] = 1.0
    story.activity[at] = "回收未定" if cash is None else "选择权"
    return story


class Paths:
    def __init__(self, prices, events, delist, rights=None):
        self.prices = prices
        self.days = prices.days
        self.events = {k: g.sort_values("date") for k, g in events.groupby("code")}
        self.delist = delist
        self.rights = {} if rights is None else rights
        self._paths: dict[str, Path] = {}
        self.days_in_month = self.days.to_series().groupby(self.days.to_period("M")).nth(5).to_numpy()
        self.monthly = self.days.get_indexer(self.days_in_month)
        self.calendar = {self.days[i].to_period("M"): i for i in self.monthly}

    def raw(self, code):
        r = self.prices
        n = len(self.days)
        tq = r.row(code, "volume") > 0
        tb = r.row(code, "active", "b") == 1
        q = np.where(tq, r.row(code, "close"), np.nan)
        b = np.where(tb, r.row(code, "close", "b"), np.nan)
        price, conflict = combine(q, b)
        real = np.isfinite(price)
        close = forward(price)
        down = r.row(code, "down_limit")
        sell = real & (~np.isfinite(down) | (down <= 0) | (close > down + 0.004))
        fact = r.row(code, "factor")
        ref = r.row(code, "factor", "b")
        steps_q = ratio_on_quotes(fact, real)
        steps_b = ratio_on_quotes(ref, real)
        # 现金分红与送转明确时单独建账。否则使用供应商的权息调整，配股不追加本金。
        use_q = real & np.isfinite(fact) & (fact > 0)
        use_b = real & np.isfinite(ref) & (ref > 0)
        chosen = np.where(use_q, steps_q, steps_b)
        alt = np.where(use_b, steps_b, steps_q)
        # 复核链按第二来源当日收盘和权息参考前收重建。
        # 原始因子链单独留存，避免把有冲突的因子覆盖成一致。
        backup_close = forward(b)
        previous = r.row(code, "previous", "b")
        lag = np.r_[np.nan, backup_close[:-1]]
        valid = tb & np.isfinite(previous) & (previous > 0) & np.isfinite(lag)
        reference = alt.copy()
        reference[valid] = lag[valid] / previous[valid]
        alternative = forward(np.where(np.isfinite(b), b, price))
        explicit = chosen.copy()
        paid = np.zeros(n, int)
        uncertain = conflict.copy()
        unusual = real & (np.abs(chosen - 1) > 1e-5)
        allocations = {}
        notes = []
        if code in self.events:
            for e in self.events[code].itertuples():
                ex = self.days.searchsorted(pd.Timestamp(e.date))
                i = first_true(real, ex)
                if i is None or i == 0 or not np.isfinite(close[i - 1]):
                    continue
                prior = allocations.get(i, (0.0, 0.0, True))
                allocations[i] = (
                    prior[0] + (1 + prior[1]) * e.cash,
                    (1 + prior[1]) * (1 + e.stock) - 1,
                    prior[2] and e.verified,
                )
            for i, (cash, stock, ok) in allocations.items():
                step = distribution_factor(close[i], cash, stock)
                prev = close[i - 1]
                rule = DIFFERENTIAL.get((code, str(self.days[i].date())))
                ex_cash, ex_stock = rule[2:4] if rule else (cash, stock)
                theoretical = (1 + ex_stock) * prev / (prev - ex_cash) if prev > ex_cash else np.nan
                err = abs(chosen[i] / theoretical - 1)
                # 大额特殊分配或配股同时发生时，不把完整原始因子与分红再叠加。
                use = bool(ok and np.isfinite(err) and err <= 0.01)
                if use:
                    explicit[i] = step
                    paid[i] = cash > 0
                    unusual[i] = False
                uncertain[i] |= not ok or not use
                notes.append(
                    {
                        "code": code,
                        "date": self.days[i],
                        "cash": cash,
                        "stock": stock,
                        "verified": ok,
                        "used": use,
                        "factor": chosen[i],
                        "other": alt[i],
                        "theory": theoretical,
                        "reinvest": step,
                        "diff": err,
                    }
                )
        # 归档因子精度切换时可能微跳。没有分配记录且另一行情的前收完全不变时，
        # 不把千分之一内数值抖动当作股东收益。原始因子另存供比较。
        no_event = valid & (lag == previous) & (np.abs(chosen - 1) <= 0.001)
        no_event[list(allocations)] = False
        explicit[no_event] = 1.0
        unusual[no_event] = False
        # 配股登记、上市与除权可能跨日。只有两路都发生对应除权、且无同日分红时
        # 才做放弃认购的压力测试。该检查在入场后进行，不影响样本。
        rights_step = np.ones(n)
        for date in self.rights.get(code, ()):
            around = np.abs((self.days - date).days) <= 15
            hit = np.flatnonzero(around & unusual & valid & (chosen > 1.01) & (reference > 1.01))
            hit = [i for i in hit if i not in allocations]
            if len(hit) > 1:
                raise ValueError(f"配股生效日不唯一 {code} {date}")
            if hit:
                rights_step[hit[0]] = chosen[hit[0]]
        uncertain |= np.abs(chosen / alt - 1) > 0.01
        primary = close * explicit.cumprod()
        return Path(
            close,
            real,
            sell,
            primary,
            close * chosen.cumprod(),
            alternative * reference.cumprod(),
            close * alt.cumprod(),
            primary.copy(),
            np.zeros(n, bool),
            uncertain,
            paid,
            unusual,
            rights_step,
            np.full(n, "", dtype="<U6"),
            use_q & use_b,
            notes,
        )

    def get(self, code):
        if code in self._paths:
            return self._paths[code]
        story = self.raw(code)
        event = SWAPS.get(code) or OPTIONS.get(code) or UNCERTAIN.get(code)
        if event:
            at = int(self.days.searchsorted(pd.Timestamp(event.date)))
            if code in SWAPS:
                other = self.get(event.instrument)
                i = first_true(other.real, at)
                if i is None:
                    raise ValueError(f"缺少后继证券 {code}")
                chain(story, other, i, event.ratio)
            else:
                apply_exit(story, at, event.ratio if code in OPTIONS else None)
        elif pd.notna(self.delist.get(code)) and self.delist[code] <= self.days[-1]:
            raise ValueError(f"未裁决退出事件 {code}")
        self._paths[code] = story
        return story

    def assess(self, code, entry, exit_, delay=0):
        path = self.get(code)
        start = self.days.get_loc(entry) + delay
        stop = self.days.get_loc(exit_) + delay
        if stop >= len(self.days):
            return None
        if not path.real[start] or not path.total[start] > 0:
            if delay:
                return None
            raise ValueError(f"入场价格缺失 {code} {entry}")
        if delay:
            up = self.prices.row(code, "up_limit")[start]
            if np.isfinite(up) and up > 0 and path.close[start] >= up - 0.004:
                return None
        tail = path.total[start:] / path.total[start]
        end = stop - start
        wealth = tail[: end + 1]
        if not np.isfinite(wealth).all() or (wealth < 0).any():
            raise ValueError("持有路径缺失")
        mark = float(wealth[-1])
        months = self.monthly[(self.monthly > start) & (self.monthly <= stop)]
        if len(months) < 24:
            raise ValueError("持有窗口不完整")
        events = path.activity[start + 1 : stop + 1]
        rights = bool((events == "选择权").any())
        unknown = bool(path.unclear[stop])
        avail = first_true(path.sell, stop) if not (unknown or rights) else None
        if not delay and self.days[stop].to_period("M") not in self.calendar:
            raise ValueError("到期交易日错误")
        obs = self.days[months[-1]].to_period("M")
        window = path.total[months] / path.total[start]
        subscription = path.rights_step[start + 1 : stop + 1]
        skipped = subscription.cumprod()
        no_rights = mark / skipped[-1]
        no_rights_peak = (window[-12:] / skipped[months[-12:] - start - 1]).max()
        support = path.secondary_ok[start : stop + 1].sum() / max(1, path.real[start : stop + 1].sum())
        rec = {}
        realised = (path.total >= path.total[start]) & (path.sell | (path.activity == "选择权"))
        recovery = first_true(realised, stop + 1) if mark < 1 else None
        for h in (12, 24):
            later = self.calendar.get(obs + h)
            valid = not unknown and later is not None
            if valid and path.unclear[later] and not (recovery is not None and recovery <= later):
                valid = False
            rec[f"follow{h}"] = bool(valid)
            rec[f"recovered{h}"] = (
                bool(recovery is not None and recovery <= later) if valid and mark < 1 else np.nan
            )
        return dict(
            terminal=mark,
            quoted=float(path.quoted[stop] / path.quoted[start]),
            no_rights=float(no_rights),
            no_rights_peak=float(no_rights_peak),
            placements=int((subscription > 1).sum()),
            other=float(path.second[stop] / path.second[start]),
            vendor=float(path.vendor[stop] / path.vendor[start]),
            last_mark=float(path.last_value[stop] / path.last_value[start]),
            drawdown=float((wealth / np.maximum.accumulate(wealth) - 1).min()),
            peak12=float(window[-12:].max()),
            peak24=float(window[-24:].max()),
            halted=int((~path.real[start : stop + 1]).sum()),
            stale=bool(not path.real[stop] and not (rights or unknown)),
            exit_limit=bool(path.real[stop] and not path.sell[stop]),
            executable_day=self.days[avail] if avail is not None else pd.NaT,
            executable=path.total[avail] / path.total[start]
            if avail is not None
            else (mark if rights else np.nan),
            unknown=unknown,
            exchanged=bool((events == "换股").any()),
            option=rights,
            dubious=int(path.quality[start + 1 : stop + 1].sum()),
            matched_days=support,
            payouts=int(path.paid[start + 1 : stop + 1].sum()),
            other_actions=int(path.extra[start + 1 : stop + 1].sum()),
            recovery=self.days[recovery] if recovery is not None else pd.NaT,
            **rec,
        )
