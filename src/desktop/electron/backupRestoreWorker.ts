import { parentPort, workerData } from "node:worker_threads";
import { readBackupFile } from "./storage/backupFile";

interface WorkerInput {
  filePath: string;
  schemaVersion: number;
  schemaFingerprint: string;
}

const { filePath, schemaVersion, schemaFingerprint } = workerData as WorkerInput;

void readBackupFile(filePath, schemaVersion, schemaFingerprint).then(
  (data) => parentPort?.postMessage({ success: true, data }),
  (error: unknown) =>
    parentPort?.postMessage({
      success: false,
      error: error instanceof Error ? error.message : String(error),
    }),
);
