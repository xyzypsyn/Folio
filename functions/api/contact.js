const LIMITS = { name: 100, email: 254, message: 4000 };

function reply(body, status) {
  return Response.json(body, {
    status,
    headers: { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" },
  });
}

export async function onRequestPost({ request, env }) {
  if (!env.CONTACT_DB || !env.RATE_LIMIT_SECRET) {
    return reply({ error: "Contact is not configured yet." }, 503);
  }
  const origin = request.headers.get("Origin");
  if (origin && origin !== new URL(request.url).origin) {
    return reply({ error: "Invalid origin." }, 403);
  }
  if (!request.headers.get("Content-Type")?.startsWith("multipart/form-data")) {
    return reply({ error: "Invalid form." }, 400);
  }
  if (Number(request.headers.get("Content-Length")) > 16384) {
    return reply({ error: "Message is too long." }, 413);
  }
  const bytes = await request.arrayBuffer();
  if (bytes.byteLength > 16384) return reply({ error: "Message is too long." }, 413);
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
  if (form.get("website")) return reply({ ok: true }, 201);
  const fields = {};
  for (const [key, max] of Object.entries(LIMITS)) {
    const value = form.get(key) ?? "";
    if (typeof value !== "string" || value.length > max) {
      return reply({ error: `Invalid ${key}.` }, 400);
    }
    fields[key] = value.trim();
  }
  if (!fields.name || !fields.email || !fields.message) {
    return reply({ error: "Name, email, and message are required." }, 400);
  }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(fields.email)) {
    return reply({ error: "Enter a valid email address." }, 400);
  }
  const ip = request.headers.get("CF-Connecting-IP") || "";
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
    const result = await env.CONTACT_DB.prepare(
      "INSERT INTO contact_messages (id, created_at, rate_key, name, email, message) " +
      "SELECT ?, ?, ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM contact_messages " +
      "WHERE handled_at IS NULL) < 500"
    ).bind(crypto.randomUUID(), new Date().toISOString(), rateKey,
      fields.name, fields.email, fields.message).run();
    if (!result.meta?.changes) {
      return reply({ error: "The Contact inbox is full. Please try later." }, 503);
    }
  } catch (error) {
    if (String(error).includes("UNIQUE constraint failed")) {
      return reply({ error: "Please wait a few minutes before sending another message." }, 429);
    }
    return reply({ error: "Could not save your message." }, 500);
  }
  try {
    const cutoff = new Date(Date.now() - 30 * 86400000).toISOString();
    await env.CONTACT_DB.prepare(
      "DELETE FROM contact_messages WHERE handled_at IS NOT NULL AND handled_at < ?"
    ).bind(cutoff).run();
  } catch {
    // The message was saved; cleanup can retry on a later message.
  }
  return reply({ ok: true }, 201);
}
