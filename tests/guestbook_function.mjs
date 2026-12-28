import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { onRequestGet, onRequestPost } from "../functions/api/guestbook.js";

const sqlite = new DatabaseSync(":memory:");
sqlite.exec(readFileSync(new URL("../migrations/0002_guestbook.sql", import.meta.url), "utf8"));
const db = {
  prepare(sql) {
    return {
      bind(...params) {
        return {
          async run() { return { meta: { changes: sqlite.prepare(sql).run(...params).changes } }; },
          async all() { return { results: sqlite.prepare(sql).all(...params) }; },
        };
      },
    };
  },
};
const env = { GUESTBOOK_DB: db, RATE_LIMIT_SECRET: "test-only-key" };

function post(name, message, visibility, ip) {
  const form = new FormData();
  form.set("name", name);
  form.set("message", message);
  if (visibility !== undefined) form.set("visibility", visibility);
  form.set("website", "");
  return onRequestPost({
    env,
    request: new Request("https://example.test/api/guestbook", {
      method: "POST", body: form, headers: { "CF-Connecting-IP": ip },
    }),
  });
}
function get() {
  return onRequestGet({ env, request: new Request("https://example.test/api/guestbook") });
}

assert.equal((await post("A", "<script>text</script>", undefined, "192.0.2.1")).status, 201);
let privateReply = await post("B", "Private note", "private", "192.0.2.2");
assert.equal(privateReply.status, 400);
assert.match((await privateReply.json()).error, /Use Submit/);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM guestbook_entries").get().n, 1);
sqlite.prepare(
  "INSERT INTO guestbook_entries " +
  "(id, created_at, name, message, visibility, rate_key) " +
  "VALUES ('legacy-private', '2020-01-01T00:00:00Z', 'B', 'Private note', 'private', 'legacy-key')"
).run();
let response = await get();
let body = await response.json();
assert.equal(body.entries.length, 1);
assert.equal(body.entries[0].name, "A");
assert.equal(body.entries[0].message, "<script>text</script>");
assert.ok(!JSON.stringify(body).includes("Private note"));
assert.equal((await post("C", "Invalid", "other", "192.0.2.3")).status, 400);
assert.equal((await post("A", "Again", undefined, "192.0.2.1")).status, 429);

sqlite.prepare("UPDATE guestbook_entries SET hidden = 1 WHERE name = 'A'").run();
body = await (await get()).json();
assert.equal(body.entries.length, 0);

sqlite.prepare("UPDATE guestbook_entries SET handled_at = '2020-01-01T00:00:00Z' WHERE name = 'B'").run();
assert.equal((await post("C", "Fresh", undefined, "192.0.2.4")).status, 201);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM guestbook_entries WHERE name = 'B'").get().n, 0);
assert.equal(sqlite.prepare("SELECT COUNT(*) AS n FROM guestbook_entries WHERE visibility = 'private'").get().n, 0);
assert.equal((await post("", "No name", undefined, "192.0.2.5")).status, 201);
assert.equal(sqlite.prepare("SELECT name FROM guestbook_entries WHERE message = 'No name'").get().name, "Anonymous");
assert.equal((await post("", "", undefined, "192.0.2.6")).status, 201);
assert.equal(sqlite.prepare("SELECT name FROM guestbook_entries WHERE message = ''").get().name, "Anonymous");
console.log("Guestbook public-only signing, anonymous default, rate limit, hide, and cleanup passed.");
