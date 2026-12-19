const LIMITS = {
  name: 100, email: 254, phone: 40, instagram: 300, tiktok: 300,
  youtube: 300, facebook: 300, x: 300, bluesky: 300, website: 300,
  substack: 300, discord: 300, discord_invite: 300, telegram: 300,
  whatsapp: 300, reddit: 300, signal: 300, spotify: 300, other_links: 1200,
  message: 4000,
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
  const anonymous = form.get("anonymous") === "on";
  if (!anonymous && !fields.name) return reply({ error: "Name is required." }, 400);
  if (anonymous) fields.name = "Anonymous";
  if (fields.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(fields.email)) {
    return reply({ error: "Invalid email." }, 400);
  }
  if (fields.website && !/^https?:\/\//i.test(fields.website)) {
    return reply({ error: "Website must begin with http:// or https://." }, 400);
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
    await env.SUBMISSIONS_DB.prepare(
      "INSERT INTO submissions (id, created_at, rate_key, data) VALUES (?, ?, ?, ?)"
    ).bind(crypto.randomUUID(), new Date().toISOString(), rateKey, JSON.stringify({ ...fields, anonymous })).run();
  } catch (error) {
    if (String(error).includes("UNIQUE constraint failed")) {
      return reply({ error: "Please wait a few minutes before submitting again." }, 429);
    }
    return reply({ error: "Could not save your submission." }, 500);
  }
  return reply({ ok: true }, 201);
}
