import { dirname, join } from "node:path";

export function profileDirectory(options: {
  packaged: boolean;
  executable: string;
  smokeDirectory?: string;
  cwd: string;
}): string {
  if (options.packaged) return join(dirname(options.executable), "data");
  if (options.smokeDirectory) return join(options.smokeDirectory, "profile");
  return join(options.cwd, ".userData");
}
