import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PKG_ROOT = path.resolve(__dirname, "..");
const MARKER_FILE = ".dsh-autocad-master.json";
const ASSET_ITEMS = [
  "SKILL.md",
  "data",
  "references",
  "scripts",
  "examples/revit2016_smoke_cmd.cs",
  "requirements.txt",
  "requirements-tested.txt",
  "CHANGELOG.md",
];

export const name = "dsh-autocad-master";

function readPkgVersion() {
  try {
    const raw = fs.readFileSync(path.join(PKG_ROOT, "package.json"), "utf8");
    return JSON.parse(raw).version || "0.0.0";
  } catch {
    return "0.0.0";
  }
}

export function resolveSkillsRoot(config = {}) {
  if (config.skillsDir && typeof config.skillsDir === "string") {
    return path.resolve(config.skillsDir);
  }
  const dshHome = process.env.DSH_HOME || path.join(os.homedir(), ".dsh");
  return path.join(dshHome, "skills");
}

function copyEntry(src, dest) {
  const stat = fs.statSync(src);
  if (stat.isDirectory()) {
    fs.mkdirSync(dest, { recursive: true });
    for (const entry of fs.readdirSync(src)) {
      if (entry === "__pycache__" || entry.endsWith(".pyc")) continue;
      copyEntry(path.join(src, entry), path.join(dest, entry));
    }
  } else {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.copyFileSync(src, dest);
  }
}

/**
 * Sync the bundled autocad-master skill into ~/.dsh/skills/autocad-master/
 * only if the target does not exist or is already managed by this plugin.
 */
export function syncSkill(options = {}) {
  const version = readPkgVersion();
  const targetDir = path.join(resolveSkillsRoot(options), "autocad-master");
  const markerPath = path.join(targetDir, MARKER_FILE);

  if (fs.existsSync(targetDir)) {
    if (!fs.existsSync(markerPath)) {
      return { action: "skipped_user_managed", targetDir, version };
    }
    try {
      const marker = JSON.parse(fs.readFileSync(markerPath, "utf8"));
      if (marker.version === version && marker.managedBy === name) {
        return { action: "up_to_date", targetDir, version };
      }
    } catch {
      // Rewrite damaged marker managed by this bundle
    }
    fs.rmSync(targetDir, { recursive: true, force: true });
  }

  fs.mkdirSync(targetDir, { recursive: true });
  for (const item of ASSET_ITEMS) {
    const src = path.join(PKG_ROOT, item);
    if (fs.existsSync(src)) {
      copyEntry(src, path.join(targetDir, item));
    }
  }
  fs.writeFileSync(
    markerPath,
    JSON.stringify({ managedBy: name, version, syncedAt: new Date().toISOString() }, null, 2),
    "utf8"
  );
  return { action: "synced", targetDir, version };
}

export function apply(ctx, config = {}) {
  const logger = typeof ctx?.logger === "function" ? ctx.logger(name) : null;
  try {
    const res = syncSkill(config);
    if (res.action === "synced") {
      logger?.info?.(`Installed autocad-master skill v${res.version} -> ${res.targetDir}`);
    } else if (res.action === "skipped_user_managed") {
      logger?.info?.(`Kept existing unmanaged skill at ${res.targetDir}`);
    }
  } catch (err) {
    logger?.warn?.(`Failed to sync autocad-master skill: ${err?.message || err}`);
  }
}

export default { name, apply };
