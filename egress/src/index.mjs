// Authenticated egress proxy for cinema sources that refuse non-Australian IPs.
//
// GitHub Actions runners are in US datacentres; Reading (CloudFront/WAF)
// answers them 403 while Australian clients get 200. A Durable Object pinned
// to the Oceania location hint ("oc") executes in an Australian colo
// regardless of where the caller runs, so CI reaches Reading through an
// Australian egress path. FoMo's API (Imunify360) similarly 403s GitHub
// runners and answers 200 through the same Australian egress path.
//
// Village is deliberately absent: its Cloudflare WAF still returns 403 to this
// worker because the visitor-country signal follows the caller, so the Village
// adapter falls back to Flicks when its index is blocked (see
// cinemelb/adapters/village.py).
//
// Routes: GET /<source>/<path>?<query>
//   reading -> https://prod-api.readingcinemas.com.au
//   fomo    -> https://api.fomocinemas.com.au
// Every request must carry X-Egress-Key matching the EGRESS_KEY secret.

const HOSTS = {
  reading: "https://prod-api.readingcinemas.com.au",
  fomo: "https://api.fomocinemas.com.au",
};

const UA =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

function authorized(request, env) {
  const expected = env.EGRESS_KEY || "";
  const given = request.headers.get("X-Egress-Key") || "";
  if (!expected || given.length !== expected.length) return false;
  let diff = 0;
  for (let i = 0; i < given.length; i++) {
    diff |= given.charCodeAt(i) ^ expected.charCodeAt(i);
  }
  return diff === 0;
}

export class Egress {
  async fetch(request) {
    const target = request.headers.get("X-Egress-Target");
    if (!target) return new Response("missing target", { status: 400 });
    const headers = new Headers({
      "User-Agent": UA,
      "Accept": request.headers.get("Accept") || "application/json",
      "Accept-Language": "en-AU,en;q=0.9",
    });
    const auth = request.headers.get("Authorization");
    if (auth) headers.set("Authorization", auth);
    let upstream;
    try {
      upstream = await fetch(target, { method: "GET", headers, redirect: "manual" });
    } catch (err) {
      return Response.json({ error: String(err) }, { status: 502 });
    }
    const out = new Headers();
    const ct = upstream.headers.get("Content-Type");
    if (ct) out.set("Content-Type", ct);
    return new Response(upstream.body, { status: upstream.status, headers: out });
  }
}

export default {
  async fetch(request, env) {
    if (!authorized(request, env)) return new Response("forbidden", { status: 401 });
    if (request.method !== "GET") return new Response("method not allowed", { status: 405 });
    const url = new URL(request.url);
    const [, source, ...rest] = url.pathname.split("/");
    const origin = HOSTS[source];
    if (!origin) return new Response("unknown source", { status: 404 });
    const target = origin + "/" + rest.join("/") + url.search;
    const forward = new Request(request.url, {
      headers: {
        "X-Egress-Target": target,
        "Accept": request.headers.get("Accept") || "application/json",
      },
    });
    const auth = request.headers.get("Authorization");
    if (auth) forward.headers.set("Authorization", auth);
    const stub = env.EGRESS.get(env.EGRESS.idFromName("au"), { locationHint: "oc" });
    return stub.fetch(forward);
  },
};
