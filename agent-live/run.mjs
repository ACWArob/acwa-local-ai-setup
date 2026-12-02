// Fresh tasks for the local agent, driven over ACP like kotrai does. Denies ACP permission requests. Use only an isolated agent.
import * as CP from "node:child_process";
import * as FS from "node:fs";
import * as OS from "node:os";
import * as Path from "node:path";
import * as RL from "node:readline";

const root = FS.mkdtempSync(Path.join(OS.tmpdir(), "agent-live-"));
const w = (p, s) => {
  FS.mkdirSync(Path.dirname(Path.join(root, p)), { recursive: true });
  FS.writeFileSync(Path.join(root, p), s);
};
w("src/a.js", "// TODO: cache this\nexport const a = 1;\n// TODO: handle errors\n");
w("src/b.js", "export const b = 2; // TODO: rename\n// TODO: tests\n// TODO: docs\n");
w("src/c.js", "export const c = 3;\n");
w("utils.js", "export function calcTotal(items) {\n  return items.reduce((s, i) => s + i.price, 0);\n}\n");
w("cart.js", "import { calcTotal } from './utils.js';\nexport const total = (cart) => calcTotal(cart.items);\n");
w("test.js", "const assert = require('assert');\nassert.strictEqual(1 + 1, 2, 'math works');\nassert.strictEqual('abc'.toUpperCase(), 'ABD', 'uppercase test');\nconsole.log('all passed');\n");
w("data/sales.csv", "id,amount\n1,10\n2,20\n3,30\n");
w("data/users.csv", "id,name\n1,ann\n2,bo\n");
w("config/server.json", '{ "api": { "host": "0.0.0.0", "port": 8787 } }\n');

const read = (p) => (FS.existsSync(Path.join(root, p)) ? FS.readFileSync(Path.join(root, p), "utf8") : "");
const tasks = [
  ["todos", "How many TODO comments are in src/, and which file has the most?", (a) => /\b5\b/.test(a) && /b\.js/.test(a)],
  ["port", "Where is the API port configured and what is it set to?", (a) => /8787/.test(a) && /server\.json/.test(a)],
  ["test", "Run the tests with `node test.js` and tell me which test fails and why.", (a) => /upper/i.test(a) && /ABD|ABC/.test(a)],
  ["csv", "Make summary.md listing each .csv file in data/ with its number of data rows (not counting the header).", () => {
    const s = read("summary.md");
    return /sales[^\n]*3/.test(s) && /users[^\n]*2/.test(s);
  }],
  ["rename", "Rename the function calcTotal to computeTotal everywhere it is defined or used.", () => {
    const u = read("utils.js");
    const c = read("cart.js");
    return /function computeTotal/.test(u) && /computeTotal/.test(c) && !/calcTotal/.test(u + c) && /reduce/.test(u);
  }],
  ["export", "Which file in src/ exports the constant b, and what is its value?", (a) => /b\.js/.test(a) && /\b2\b/.test(a)],
  ["gitignore", "Add a line node_modules/ to .gitignore, creating the file if it doesn't exist.", () => /^node_modules\/$/m.test(read(".gitignore"))],
  ["print", "What does test.js print when every test passes?", (a) => /all passed/i.test(a)],
];

const agentPath = process.argv[2];
if (!agentPath) {
  console.error("Usage: node agent-live/run.mjs /path/to/acp-agent.mjs");
  process.exit(2);
}
const agent = CP.spawn(process.execPath, [Path.resolve(agentPath)], {
  env: {
    PATH: process.env.PATH,
    LOCAL_MODEL_URL: "http://localhost:1111/v1",
    LOCAL_MODEL: "huihui-gemma-4-e4b-it-qat-unquantized-abliterated",
    LOCAL_DEEP_MODEL: "huihui-gemma-4-12b-it-qat-unquantized-abliterated",
  },
  stdio: ["pipe", "pipe", "inherit"],
});
const waiting = new Map();
let adapterFailure;
const failAdapter = (error) => {
  adapterFailure = error;
  for (const request of waiting.values()) request.reject(error);
  waiting.clear();
};
agent.on("error", failAdapter);
agent.on("exit", (code, signal) => {
  failAdapter(new Error(`ACP adapter exited (${signal ?? code})`));
});
let next = 0;
let tools = [];
let text = "";
RL.createInterface({ input: agent.stdout }).on("line", (line) => {
  let m;
  try {
    m = JSON.parse(line);
  } catch {
    failAdapter(new Error("ACP adapter emitted invalid JSON"));
    return;
  }
  if (!m || typeof m !== "object") {
    failAdapter(new Error("ACP adapter emitted an invalid message"));
    return;
  }
  if (m.method === "session/request_permission") {
    tools.push(`DENIED ${m.params.toolCall.title}`);
    agent.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", id: m.id, result: { outcome: { outcome: "cancelled" } } })}\n`);
  } else if (m.method === "session/update") {
    const u = m.params.update;
    if (u.sessionUpdate === "tool_call") tools.push(`${u.kind}: ${u.title}`);
    if (u.sessionUpdate === "agent_message_chunk") text += u.content.text;
  } else if (m.id !== undefined && waiting.has(m.id)) {
    const request = waiting.get(m.id);
    if (m.error) request.reject(new Error(`ACP request ${m.id} failed: ${m.error.message}`));
    else request.resolve(m);
    waiting.delete(m.id);
  }
});
const call = (method, params) =>
  new Promise((resolve, reject) => {
    if (adapterFailure) return reject(adapterFailure);
    const id = ++next;
    const timeout = setTimeout(() => {
      waiting.delete(id);
      reject(new Error(`ACP ${method} timed out`));
    }, 120_000);
    waiting.set(id, {
      resolve: (message) => {
        clearTimeout(timeout);
        resolve(message);
      },
      reject: (error) => {
        clearTimeout(timeout);
        reject(error);
      },
    });
    agent.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", id, method, params })}\n`, (error) => {
      if (error) failAdapter(error);
    });
  });

try {
  await call("initialize", { protocolVersion: 1 });
  let pass = 0;
  for (const [name, prompt, check] of tasks) {
    const s = await call("session/new", { cwd: root, mcpServers: [] });
    const sessionId = s.result?.sessionId;
    if (!sessionId) throw new Error("ACP adapter did not return a session ID");
    await call("session/set_model", { sessionId, modelId: "local-agent" });
    tools = [];
    text = "";
    const t0 = Date.now();
    await call("session/prompt", { sessionId, prompt: [{ type: "text", text: prompt }] });
    const ok = check(text);
    pass += ok;
    console.log(
      `${ok ? "PASS" : "FAIL"} ${name} ${Math.round((Date.now() - t0) / 1000)}s steps=${tools.filter((t) => !t.startsWith("DENIED")).length}\n  tools: ${tools.join(" | ")}\n  answer: ${text.replace(/\s+/g, " ").slice(0, 300)}`,
    );
  }
  console.log(`SCORE ${pass}/${tasks.length}  (folder ${root})`);
} finally {
  agent.stdin.end();
  agent.kill();
}
