const PUBLIC_LIMIT = 500;
const MESSAGE_LIMIT = 2000;

function reply(body, status = 200) {
  return Response.json(body, {
    status,
    headers: { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" },
  });
}

export async function onRequestGet({ request, env }) {
  if (!env.GUESTBOOK_DB) return reply({ error: "Guestbook is not configured yet." }, 503);
  const page = Number(new URL(request.url).searchParams.get("page") || "1");
  if (!Number.isSafeInteger(page) || page < 1 || page > 1000) {
    return reply({ error: "Invalid page." }, 400);
  }
  try {
    const rows = await env.GUESTBOOK_DB.prepare(
      "SELECT id, created_at, name, message FROM guestbook_entries " +
      "WHERE visibility = 'public' AND hidden = 0 " +
      "ORDER BY created_at DESC, id DESC LIMIT 21 OFFSET ?"
    ).bind((page - 1) * 20).all();
    return reply({ entries: rows.results.slice(0, 20), has_next: rows.results.length > 20 });
  } catch {
    return reply({ error: "Could not load guestbook entries." }, 500);
  }
}

export async function onRequestPost({ request, env }) {
  if (!env.GUESTBOOK_DB || !env.RATE_LIMIT_SECRET) {
    return reply({ error: "Guestbook is not configured yet." }, 503);
  }
  const origin = request.headers.get("Origin");
  if (origin && origin !== new URL(request.url).origin) {
    return reply({ error: "Invalid origin." }, 403);
  }
  if (!request.headers.get("Content-Type")?.startsWith("multipart/form-data")) {
    return reply({ error: "Invalid form." }, 400);
  }
  if (Number(request.headers.get("Content-Length")) > 8192) {
    return reply({ error: "Message is too long." }, 413);
  }
  const bytes = await request.arrayBuffer();
  if (bytes.byteLength > 8192) return reply({ error: "Message is too long." }, 413);
  let form;
  try {
    form = await new Request(request.url, {
      method: "POST",
      headers: { "Content-Type": request.headers.get("Content-Type") },
      body: bytes,
    }).formData();
  } catch {
    return reply({ error: "Invalid form." }, 400);
  }
  const name = form.get("name");
  const message = form.get("message");
  if (form.getAll("visibility").some((value) => value !== "public")) {
    return reply({ error: "Guestbook messages are public. Use Submit for a private message." }, 400);
  }
  if ((name !== null && typeof name !== "string") ||
      (typeof name === "string" && name.trim().length > 100) ||
      (message !== null && typeof message !== "string") ||
      (typeof message === "string" && message.length > MESSAGE_LIMIT) ||
      form.get("website")) {
    return reply({ error: "The Guestbook entry is invalid or too long." }, 400);
  }
  const displayName = (name || "").trim() || "Anonymous";
  const entryMessage = (message || "").trim();
  const ip = request.headers.get("CF-Connecting-IP");
  if (!ip) return reply({ error: "Could not verify this message." }, 400);
  const bucket = Math.floor(Date.now() / 600000);
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(env.RATE_LIMIT_SECRET),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const digest = await crypto.subtle.sign(
    "HMAC", key, new TextEncoder().encode(`${ip}:${bucket}`),
  );
  const rateKey = Array.from(new Uint8Array(digest),
    (byte) => byte.toString(16).padStart(2, "0")).join("");
  try {
    const db = env.GUESTBOOK_DB;
    const id = crypto.randomUUID();
    const createdAt = new Date().toISOString();
    await db.prepare(
      "INSERT INTO guestbook_entries " +
      "(id, created_at, name, message, visibility, rate_key) VALUES (?, ?, ?, ?, 'public', ?)"
    ).bind(id, createdAt, displayName, entryMessage, rateKey).run();
  } catch (error) {
    if (String(error).includes("UNIQUE constraint failed")) {
      return reply({ error: "Please wait a few minutes before posting again." }, 429);
    }
    return reply({ error: "Could not save your message." }, 500);
  }
  try {
    const db = env.GUESTBOOK_DB;
    await db.prepare(
      "DELETE FROM guestbook_entries WHERE id IN (" +
      "SELECT id FROM guestbook_entries WHERE visibility = 'public' " +
      "ORDER BY created_at DESC, id DESC LIMIT -1 OFFSET ?)"
    ).bind(PUBLIC_LIMIT).run();
    const cutoff = new Date(Date.now() - 30 * 86400000).toISOString();
    await db.prepare(
      "DELETE FROM guestbook_entries WHERE visibility = 'private' " +
      "AND handled_at IS NOT NULL AND handled_at < ?"
    ).bind(cutoff).run();
  } catch {
    // A saved message must not be reported as failed because cleanup can retry later.
  }
  return reply({ ok: true, visibility: "public" }, 201);
}
