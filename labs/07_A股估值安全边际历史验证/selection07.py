"""在当期交易截面上筛市值和可成交状态，独立保留未获估值的公司。"""

from __future__ import annotations

from decimal import Decimal

import numpy as np
import pandas as pd
from feeds07 import market_reference
from history07 import A_CODE, PANEL, early_cross

LIMIT = 50_000_000_000
BSE = "2021-11-15"
CSRC = {
    "E48": "建筑装饰",
    "J67": "非银金融",
    "C26": "基础化工",
    "C32": "有色金属",
    "B09": "有色金属",
    "C27": "医药生物",
}


def above(price, shares):
    p, n = Decimal(str(price)), Decimal(str(shares))
    if not (p.is_finite() and n.is_finite() and p > 0 and n > 0 and n == n.to_integral_value()):
        raise ValueError("收盘价、股本不可用于判断")
    return p * n > LIMIT


def share_events(equity):
    events = (
        equity[equity.SECUCODE.str.fullmatch(A_CODE)]
        .copy()
        .rename(columns={"SECUCODE": "code", "TOTAL_SHARES": "shares"})
    )
    events["end"] = pd.to_datetime(events.END_DATE)
    events["notice"] = pd.to_datetime(events.NOTICE_DATE)
    if events.duplicated(["code", "end"]).any() or events.notice.isna().any():
        raise ValueError("股本不唯一或日期缺失")
    return events[["code", "end", "notice", "shares", "CHANGE_REASON"]].sort_values("end")


def shares_on(events, date):
    visible = events.loc[(events.end <= date) & (events.notice < date)].sort_values("end")
    return visible.drop_duplicates("code", keep="last").set_index("code")


def confirmed_shares(u, events, day):
    """同日已公告且生效的股本要与日市值一致才采纳。更晚才见到的材料仅审计。"""
    today = events.loc[(events.end <= day) & (events.notice == day)].drop_duplicates("code", keep="last")
    today = today.set_index("code").shares.reindex(u.index)
    close_match = (today * u.close / 1e8 / u.market_total - 1).abs().lt(0.0001)
    u.loc[close_match, "shares"] = today[close_match]
    u.loc[close_match, "source"] = "日市值与同日股本公告"


def sector_on(records, date):
    sub = records.loc[(records.begin <= date) & (records.end >= date)].sort_values("begin")
    return sub.drop_duplicates("code", keep="last").set_index("code").sector


def asof_industry(records, sw, day):
    last = records[(records["asof"] < day) & (records.released < day)].sort_values("asof")
    last = last.drop_duplicates("ticker", keep="last").set_index("ticker")
    code = last.industry.str[:3]
    extra = code.map(CSRC).where((day - last["asof"]).dt.days <= 93)
    return pd.DataFrame(
        {
            "sector": sw.combine_first(extra),
            "supplement": sw.isna().reindex(extra.index, fill_value=True) & extra.notna(),
            "prior_label": last.code_name,
            "csrc": last.industry,
            "csrc_day": last["asof"],
        }
    )


def tradeable(close, qty, boundary, side):
    if not (np.isfinite(close) and close > 0 and qty > 0):
        return False
    if not (np.isfinite(boundary) and boundary > 0):
        return True
    if side == "buy":
        return close < boundary - 0.004
    if side == "sell":
        return close > boundary + 0.004
    raise ValueError("交易方向未知")


class Prices:
    def __init__(self, quotes, backup):
        self.days = pd.DatetimeIndex(quotes["days"])
        if not self.days.equals(pd.DatetimeIndex(backup["days"])):
            raise ValueError("市场日历不符")
        self.q = {k: quotes[k] for k in quotes if k not in ("days", "codes")}
        self.b = {k: backup[k] for k in backup if k not in ("days", "codes")}
        self.keys = pd.Index(quotes["codes"])
        self.other = pd.Index(backup["codes"])
        if not self.keys.is_unique or not self.other.is_unique:
            raise ValueError("重复证券")
        self.qid = {c: i for i, c in enumerate(self.keys)}
        self.bid = {c: i for i, c in enumerate(self.other)}

    @classmethod
    def load(cls):
        with (
            np.load(PANEL / "quotes.npz", allow_pickle=False) as q,
            np.load(PANEL / "check.npz", allow_pickle=False) as b,
        ):
            return cls(q, b)

    def row(self, code, key, source="q"):
        table, ids = (self.q, self.qid) if source == "q" else (self.b, self.bid)
        if code not in ids:
            return np.full(len(self.days), np.nan)
        a = table[key][ids[code]].astype(float)
        if key in ("close", "previous", "up_limit", "down_limit"):
            return np.round(a, 2)
        return a

    def at(self, date, source="q"):
        index, table = (self.keys, self.q) if source == "q" else (self.other, self.b)
        i = self.days.get_loc(date)
        view = pd.DataFrame({c: a[:, i].astype(float) for c, a in table.items()}, index=index)
        for col in ("close", "up_limit", "down_limit", "previous"):
            if col in view:
                view[col] = view[col].round(2)
        return view


def bse_check(day, em, raw):
    """旧代码 835185 → 920185。用全部京市行情中的最大市值校验是否会漏选。"""
    if str(day.date()) < BSE:
        return None
    board = em[em.index.str.endswith(".BJ")]
    if board.empty:
        raise ValueError("未取得京市截面")
    top = board.TOTAL_MARKET_CAP.idxmax()
    r = board.loc[top]
    if top != "920185.BJ" or not np.isclose(raw.loc["835185.BJ", "close"], r.CLOSE_PRICE, atol=0.001):
        raise ValueError("请核查北交所新旧代码")
    if (
        r.TOTAL_MARKET_CAP > LIMIT
        or above(r.CLOSE_PRICE, r.TOTAL_SHARES)
        or abs(r.TOTAL_MARKET_CAP - r.CLOSE_PRICE * r.TOTAL_SHARES) > 1.0
    ):
        raise ValueError("京市出现入池证券，须补充可交易路径")
    return {
        "signal": day,
        "ticker": top,
        "n": len(board),
        "old": "835185.BJ",
        "price": r.CLOSE_PRICE,
        "shares": r.TOTAL_SHARES,
        "cap": r.TOTAL_MARKET_CAP / 1e8,
    }


def screen(prices, basic, sectors, events, dates, regulator, online=False):
    samples = []
    summaries = []
    beijing = []
    details = []
    for day in sorted(set(dates)):
        end = str(day.date())
        stamp = prices.days.get_loc(day)
        entry = prices.days[stamp + 1]
        t = prices.at(day)
        b = prices.at(day, "b")
        r = early_cross(day, online)
        listed = basic[(basic.list_date <= day) & (basic.delist_date.isna() | (basic.delist_date > day))]
        valid = set(listed.code)
        early = r.index[r.index.str.fullmatch(A_CODE)]
        universe = sorted(valid | set(early) | set(t.index[t.volume.gt(0)]) | set(b.index[b.active.eq(1)]))
        u = pd.DataFrame(index=pd.Index(universe, name="code"))
        u["member"] = u.index.isin(valid)
        u["raw_price"] = r.close
        u["price_q"] = t.close
        u["price_b"] = b.close
        u["has_trade"] = (
            t.volume.reindex(u.index).gt(0) | b.active.reindex(u.index).eq(1) | u.index.isin(early)
        )
        u["close"] = u.price_q.combine_first(u.raw_price).combine_first(u.price_b)
        u["listed_date"] = listed.set_index("code").list_date
        u["market_total"] = t.total_mv / 10000.0  # 万元转亿元
        industries = asof_industry(regulator, sector_on(sectors, day), day)
        u = u.join(industries)
        u["supplement"] = u.supplement.eq(True)
        u = u.join(
            shares_on(events, day)[["shares", "end", "notice"]].rename(columns={"shares": "known_shares"})
        )
        u["known_cap"] = u.known_shares * u.close / 1e8
        if end >= "2018-05-01":
            m = market_reference(end, online).set_index("SECUCODE")
            if not m.TRADE_DATE.str[:10].eq(end).all() or not m.index.is_unique:
                raise ValueError("复核行情不完整")
            u["archive_cap"] = m.TOTAL_MARKET_CAP / 1e8
            u["archive_shares"] = m.TOTAL_SHARES
            u["price_em"] = m.CLOSE_PRICE
            bf = bse_check(day, m, r)
            if bf is not None:
                beijing.append(bf)
        else:
            u[["archive_cap", "archive_shares", "price_em"]] = np.nan
        # 单独保留旧股本。若历史行情和第二份按日存档一致，用该日市值所依据的股数。
        u["gap_cap"] = u.market_total / u.known_cap - 1
        matched = (u.archive_cap / u.market_total - 1).abs() <= 0.001
        u["shares"] = u.known_shares.where(~matched, u.archive_shares)
        u["source"] = np.where(matched, "两份当日市值", "事前股本")
        confirmed_shares(u, events, day)
        u["cap"] = u.shares * u.close / 1e8

        def crosses(a, b):
            return (a.gt(500) != b.gt(500)) & a.notna() & b.notna()

        u["conflict"] = crosses(u.known_cap, u.market_total) | crosses(u.known_cap, u.archive_cap)
        u["signal"] = day
        u["entry"] = entry
        u["large"] = u[["market_total", "known_cap", "archive_cap"]].max(axis=1) > 500
        u["over"] = False
        for c in u.index[u.large & u.close.gt(0) & u.shares.gt(0)]:
            u.at[c, "over"] = above(u.at[c, "close"], u.at[c, "shares"])
        u["at_limit"] = t.close.ge(t.up_limit - 0.004).reindex(u.index, fill_value=False)
        q2 = prices.at(entry)
        b2 = prices.at(entry, "b")
        u["buy_price"] = q2.close.combine_first(b2.close)
        u["buy_volume"] = q2.volume.combine_first(b2.volume)
        u["upper"] = q2.up_limit
        u["buyable"] = [tradeable(a, b, c, "buy") for a, b, c in zip(u.buy_price, u.buy_volume, u.upper)]
        u["method_gap"] = ((u.cap / u.market_total) - 1).abs()
        u["price_gap"] = (u.price_q - u.price_b).abs()
        u["entered"] = u.over & u.has_trade & u.buyable
        u["state"] = np.select(
            [~u.has_trade, ~u.over, ~u.buyable], ["信号停牌或缺价", "未过门槛", "建仓受限"], default="可建仓"
        )
        summaries.append(
            {
                "signal": day,
                "listed": len(valid),
                "union": len(u),
                "traded": int(u.has_trade.sum()),
                "suspended": int((~u.has_trade).sum()),
                "no_shares": int((u.has_trade & u.shares.isna()).sum()),
                "no_route": int((u.entered & u.sector.isna()).sum()),
                "big": int((u.over & u.has_trade).sum()),
                "big_suspended": int((u.over & ~u.has_trade).sum()),
                "blocked": int((u.has_trade & u.over & ~u.buyable).sum()),
                "n": int(u.entered.sum()),
                "threshold_conflict": int((u.conflict & u.has_trade).sum()),
            }
        )
        samples.append(u[u.large].reset_index())
        details.append(u.reset_index())
    return (
        pd.concat(samples, ignore_index=True),
        pd.DataFrame(summaries),
        pd.DataFrame(beijing),
        pd.concat(details, ignore_index=True),
    )
