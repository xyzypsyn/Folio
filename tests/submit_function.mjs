import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { onRequestPost } from "../functions/api/submit.js";

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("../migrations/0001_submissions.sql", import.meta.url), "utf8"));
sqlite.exec(readFileSync(new URL("../migrations/0003_submissions_retention.sql", import.meta.url), "utf8"));
const db = {
  prepare(sql) {
    return {
      bind(...params) {
        return { async run() { return { meta: { changes: sqlite.prepare(sql).run(...params).changes } }; } };
      },
    };
  },
};
const env = { SUBMISSIONS_DB: db, RATE_LIMIT_SECRET: "test-only-key" };
function post(ip, name = "Visitor") {
  const form = new FormData();
  form.set("name", name);
  form.set("message", "Private contribution");
  return onRequestPost({ env, request: new Request("https://example.test/api/submit", {
    method: "POST", body: form, headers: { "CF-Connecting-IP": ip },
  }) });
}
assert.equal((await post("192.0.2.1")).status, 201);
assert.equal((await post("192.0.2.1")).status, 429);
sqlite.prepare("UPDATE submissions SET handled_at = '2020-01-01T00:00:00Z'").run();
assert.equal((await post("192.0.2.2")).status, 201);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM submissions").get().n, 1);
assert.equal((await post("192.0.2.3", "")).status, 201);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM submissions WHERE json_extract(data, '$.name') = 'Anonymous'").get().n, 1);
for (let index = 0; index < 498; index++) {
  sqlite.prepare("INSERT INTO submissions (id, created_at, rate_key, data) VALUES (?, ?, ?, ?)")
    .run(`id-${index}`, "2026-12-24T00:00:00Z", `key-${index}`, "{}");
}
assert.equal((await post("192.0.2.4")).status, 503);
console.log("Submit anonymous default, rate limit, handled retention, and unread cap passed.");
