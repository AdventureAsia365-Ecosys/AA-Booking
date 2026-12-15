// Lesson S249 (AA-935 #15), guard S313: Fargate sets HOSTNAME to the task's hostname at run time, overriding the
// Dockerfile ENV, and the Next standalone server binds to HOSTNAME, so it listens on the private IP only and the
// 127.0.0.1 health check fails. The start command must force HOSTNAME=0.0.0.0 before it loads server.js.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const DOCKERFILE = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "Dockerfile"), "utf8");

/** The image's start command: the last top-level CMD (a HEALTHCHECK's CMD is indented on its continuation line). */
function startCommand(dockerfile) {
  const lines = dockerfile.split("\n").filter((line) => /^CMD\s/.test(line));
  if (lines.length === 0) return null;
  try {
    const parsed = JSON.parse(lines[lines.length - 1].replace(/^CMD\s+/, "").trim());
    return Array.isArray(parsed) && parsed.every((part) => typeof part === "string") ? parsed : null;
  } catch {
    return null; // shell form: Fargate's HOSTNAME would win
  }
}

/** True when the command is `node -e "process.env.HOSTNAME='0.0.0.0'; ... require('./server.js')"`. */
function forcesAllInterfaces(command) {
  if (!command || command.length !== 3 || command[0] !== "node" || command[1] !== "-e") return false;
  const force = command[2].search(/process\.env\.HOSTNAME\s*=\s*["']0\.0\.0\.0["']/);
  const load = command[2].search(/require\(\s*["']\.\/server\.js["']\s*\)/);
  return force >= 0 && load > force;
}

test("this app's Dockerfile forces HOSTNAME=0.0.0.0 before it loads server.js", () => {
  assert.equal(forcesAllInterfaces(startCommand(DOCKERFILE)), true);
});

test("refuses the plain node server.js start and a HOSTNAME set after the load", () => {
  assert.equal(forcesAllInterfaces(startCommand('CMD ["node", "server.js"]\n')), false);
  assert.equal(forcesAllInterfaces(startCommand("CMD node server.js\n")), false);
  const late = `CMD ["node", "-e", "require('./server.js'); process.env.HOSTNAME='0.0.0.0'"]\n`;
  assert.equal(forcesAllInterfaces(startCommand(late)), false);
});

test("reads the start CMD, not the HEALTHCHECK's", () => {
  const text = [
    "HEALTHCHECK --interval=30s \\",
    `    CMD ["node", "-e", "process.env.HOSTNAME='0.0.0.0'; require('./server.js')"]`,
    'CMD ["node", "server.js"]',
    "",
  ].join("\n");
  assert.equal(forcesAllInterfaces(startCommand(text)), false);
});
