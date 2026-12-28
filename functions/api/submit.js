const LIMITS = {
  name: 100, email: 254, phone: 40, message: 4000,
};

function reply(body, status) {
  return Response.json(body, {
    status,
    headers: { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" },
  });
}

export async function onRequestPost({ request, env }) {
  if (!env.SUBMISSIONS_DB || !env.RATE_LIMIT_SECRET) {
    return reply({ error: "Submissions are not configured yet." }, 503);
  }
  const origin = request.headers.get("Origin");
  if (origin && origin !== new URL(request.url).origin) {
    return reply({ error: "Invalid origin." }, 403);
  }
  if (!request.headers.get("Content-Type")?.startsWith("multipart/form-data")) {
    return reply({ error: "Invalid form." }, 400);
  }
  if (Number(request.headers.get("Content-Length")) > 16384) {
    return reply({ error: "Submission is too long." }, 413);
  }
  const bytes = await request.arrayBuffer();
  if (bytes.byteLength > 16384) return reply({ error: "Submission is too long." }, 413);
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
  const fields = {};
  for (const [key, max] of Object.entries(LIMITS)) {
    const value = form.get(key) ?? "";
    if (typeof value !== "string" || value.length > max) {
      return reply({ error: `Invalid ${key}.` }, 400);
    }
    fields[key] = value.trim();
  }
  fields.name ||= "Anonymous";
  if (fields.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(fields.email)) {
    return reply({ error: "Invalid email." }, 400);
  }
  const ip = request.headers.get("CF-Connecting-IP") || "";
  if (!ip) return reply({ error: "Could not verify this submission." }, 400);
  const bucket = Math.floor(Date.now() / 600000);
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(env.RATE_LIMIT_SECRET),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const digest = await crypto.subtle.sign(
    "HMAC", key, new TextEncoder().encode(`${ip}:${bucket}`),
  );
  const rateKey = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  try {
    const result = await env.SUBMISSIONS_DB.prepare(
      "INSERT INTO submissions (id, created_at, rate_key, data) " +
      "SELECT ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM submissions " +
      "WHERE handled_at IS NULL) < 500"
    ).bind(crypto.randomUUID(), new Date().toISOString(), rateKey, JSON.stringify(fields)).run();
    if (!result.meta?.changes) {
      return reply({ error: "The submissions inbox is full. Please try later." }, 503);
    }
  } catch (error) {
    if (String(error).includes("UNIQUE constraint failed")) {
      return reply({ error: "Please wait a few minutes before submitting again." }, 429);
    }
    return reply({ error: "Could not save your submission." }, 500);
  }
  try {
    const cutoff = new Date(Date.now() - 30 * 86400000).toISOString();
    await env.SUBMISSIONS_DB.prepare(
      "DELETE FROM submissions WHERE handled_at IS NOT NULL AND handled_at < ?"
    ).bind(cutoff).run();
  } catch {
    // The submission was saved; cleanup can retry on a later submission.
  }
  return reply({ ok: true }, 201);
}
