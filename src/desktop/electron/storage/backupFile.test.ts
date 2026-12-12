import { mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";
import { readBackupFile, restoreWithSafetyBackup, writeBackupFile } from "./backupFile";
import { LocalDatabase } from "./database";
import { validateBackup } from "../domain/backupValidation";

it("同一账本的第二个连接在安全备份期间提交，覆盖必须中止", async () => {
  const directory = await mkdtemp(join(tmpdir(), "backup-concurrent-"));
  const path = join(directory, "shared.sqlite");
  const a = await LocalDatabase.open(path);
  const b = await LocalDatabase.open(path);
  try {
    const empty = validateBackup(a.exportBackup(), a.getSchemaVersion(), a.getSchemaFingerprint());
    const row = {
      id: "s1", type: "buy", symbol: "601398", securityType: "stock",
      price: 5, quantity: 100, businessDate: "2025-01-06",
      recordedAt: "2025-01-06T09:00:00Z", currency: "CNY", source: "user",
    } as const;
    a.addLedger(row);
    const restoring = restoreWithSafetyBackup(a, empty, join(directory, "safe.json"));
    b.addLedger({ ...row, id: "s2" });
    await expect(restoring).rejects.toThrow("发生写入");
    expect(a.listLedger().map((item) => item.id).sort()).toEqual(["s1", "s2"]);
  } finally {
    a.close();
    b.close();
    await rm(directory, { recursive: true, force: true });
  }
});

it.each([63, 65])(
  "主备份与覆盖前安全备份可在 %i MiB 往返",
  async (size) => {
    const directory = await mkdtemp(join(tmpdir(), "backup-files-"));
    const source = await LocalDatabase.open(join(directory, "source.sqlite"));
    const target = await LocalDatabase.open(join(directory, "target.sqlite"));
    const version = source.getSchemaVersion();
    const fingerprint = source.getSchemaFingerprint();
    try {
      const note = "a".repeat(1024 * 1024 - 3) + "元";
      for (let index = 0; index < size; index++) {
        source.addLedger({
          id: String(index),
          type: "dividend",
          symbol: "601398",
          securityType: "stock",
          businessDate: "2026-07-20",
          recordedAt: "2026-07-20T01:00:00Z",
          currency: "CNY",
          source: "user",
          amount: index + 1,
          note,
        });
      }
      const main = join(directory, "main.json");
      const safety = join(directory, "pre-restore.json");
      await writeBackupFile(main, source.exportBackup(), version, fingerprint);
      expect((await stat(main)).size > 64 * 1024 * 1024).toBe(size === 65);
      const snapshot = await readBackupFile(main, version, fingerprint);
      target.restoreBackup(snapshot);
      target.addLedger({
        id: "local",
        type: "dividend",
        symbol: "601398",
        securityType: "stock",
        businessDate: "2026-07-20",
        recordedAt: "2026-07-20T02:00:00Z",
        currency: "CNY",
        source: "user",
        amount: 1,
      });
      await restoreWithSafetyBackup(target, snapshot, safety);
      const entries = target.listLedger();
      expect(entries).toHaveLength(size);
      expect(
        entries.every(
          (entry) => entry.note === note && entry.amount === Number(entry.id) + 1,
        ),
      ).toBe(true);
      expect((await stat(safety)).size > 64 * 1024 * 1024).toBe(size === 65);
      target.restoreBackup(await readBackupFile(safety, version, fingerprint));
      expect(target.listLedger().map((entry) => entry.id)).toContain("local");
      const old = join(directory, "existing.json");
      await writeFile(old, "existing");
      await expect(
        writeBackupFile(old, source.exportBackup(), version + 1, fingerprint),
      ).rejects.toThrow();
      expect(await readFile(old, "utf8")).toBe("existing");
    } finally {
      source.close();
      target.close();
      await rm(directory, { recursive: true, force: true });
    }
  },
  90_000,
);

it("兼容旧版缩进 JSON，安全备份期间有新流水时保留现有库", async () => {
  const directory = await mkdtemp(join(tmpdir(), "backup-legacy-"));
  const db = await LocalDatabase.open(":memory:");
  try {
    const path = join(directory, "legacy.json");
    await writeFile(path, JSON.stringify(db.exportBackup(), null, 2) + "\n");
    const incoming = await readBackupFile(
      path,
      db.getSchemaVersion(),
      db.getSchemaFingerprint(),
    );
    const restoring = restoreWithSafetyBackup(db, incoming, join(directory, "safe.json"));
    db.addLedger({
      id: "concurrent",
      type: "dividend",
      symbol: "601398",
      securityType: "stock",
      businessDate: "2026-07-20",
      recordedAt: "2026-07-20T02:00:00Z",
      currency: "CNY",
      source: "user",
      amount: 1,
    });
    await expect(restoring).rejects.toThrow("发生写入");
    expect(db.listLedger().map((entry) => entry.id)).toEqual(["concurrent"]);
  } finally {
    db.close();
    await rm(directory, { recursive: true, force: true });
  }
});
