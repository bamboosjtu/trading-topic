import { expect, it } from "vitest";
import { discoverPendingDividends } from "./dividendDiscovery";

it.each([
  [0.3, 0, 0, 1],
  [0.3, 1, 0, 1],
  [0.3, 0, 2, 1],
  [0, 1, 2, 0],
])(
  "每股派息 %s、每十股送 %s 转 %s 时生成 %s 条现金候选",
  (perShare, bonusRatio, transferRatio, count) => {
    const symbol = "601398";
    const rows = discoverPendingDividends({
      stockLookup: new Map([
        [symbol, { symbol, name: "工商银行", securityType: "stock" }],
      ]),
      corporateActions: new Map([
        [
          symbol,
          {
            fetchedAt: "2026-07-20T08:00:00Z",
            dividends: [
              {
                perShare,
                bonusRatio,
                transferRatio,
                date: "2026-07-20",
                recordDate: "2026-07-17",
                paymentDate: "2026-07-20",
                status: "实施",
              },
            ],
          },
        ],
      ]),
      entries: [
        {
          id: "buy",
          type: "buy",
          symbol,
          securityType: "stock",
          quantity: 100,
          price: 10,
          businessDate: "2026-07-01",
          recordedAt: "2026-07-01T08:00:00Z",
          source: "user",
          currency: "CNY",
        },
      ],
      existingPendingKeys: new Set(),
      existingDividendKeys: new Set(),
    });
    expect(rows).toHaveLength(count);
    if (count)
      expect(rows[0]).toMatchObject({ expectedAmount: 30, holdingQuantity: 100 });
  },
);
