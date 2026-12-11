import { createReadStream, createWriteStream } from "node:fs";
import { mkdtemp, rename, rm } from "node:fs/promises";
import { dirname, join } from "node:path";
import { pipeline } from "node:stream/promises";
import { JSONParser } from "@streamparser/json";
import type { BackupPayload, ValidatedBackupPayload } from "../../shared/contracts";
import { validateBackup } from "../domain/backupValidation";
import type { LocalDatabase } from "./database";

/** 保持既有单文件 JSON 格式，避免全库序列化成一个大型字符串。 */
function* jsonChunks(backup: ValidatedBackupPayload): Generator<string> {
  yield "{";
  let separator = "";
  for (const [key, value] of Object.entries(backup)) {
    yield separator + JSON.stringify(key) + ":";
    separator = ",";
    if (Array.isArray(value)) {
      yield "[";
      for (const [index, row] of value.entries()) {
        yield (index ? "," : "") + JSON.stringify(row);
      }
      yield "]";
    } else {
      yield JSON.stringify(value);
    }
  }
  yield "}";
}

export async function writeBackupFile(
  path: string,
  payload: BackupPayload,
  version: number,
  fingerprint: string,
): Promise<void> {
  const validated = validateBackup(payload, version, fingerprint);
  const staging = await mkdtemp(join(dirname(path), ".backup-"));
  const temporary = join(staging, "backup.json");
  try {
    await pipeline(jsonChunks(validated), createWriteStream(temporary, { flags: "wx" }));
    await rename(temporary, path);
  } finally {
    await rm(staging, { recursive: true, force: true });
  }
}

export async function readBackupFile(
  path: string,
  version: number,
  fingerprint: string,
): Promise<ValidatedBackupPayload> {
  const parser = new JSONParser({ paths: ["$"], stringBufferSize: 64 * 1024 });
  let payload: unknown;
  parser.onValue = ({ value }) => {
    payload = value;
  };
  for await (const chunk of createReadStream(path)) parser.write(chunk);
  if (!parser.isEnded) parser.end();
  return validateBackup(payload, version, fingerprint);
}

/** 成功保存覆盖前的完整库后才进入 SQLite 恢复事务。 */
export async function restoreWithSafetyBackup(
  database: LocalDatabase,
  incoming: ValidatedBackupPayload,
  safetyPath: string,
): Promise<void> {
  const before = database.changeCount();
  await writeBackupFile(
    safetyPath,
    database.exportBackup(),
    database.getSchemaVersion(),
    database.getSchemaFingerprint(),
  );
  if (database.changeCount() !== before) {
    throw new Error("保存安全备份期间本地数据库发生写入，请重试恢复");
  }
  database.restoreBackup(incoming);
}
