import type { NextRequest } from "next/server";

export const maxDuration = 900;
export const dynamic = "force-dynamic";

const BACKEND_URL = (process.env.PFD_HAZOP_API_URL || "http://localhost:8010").replace(/\/$/, "");
const ALLOWED = new Set(["health", "generate", "sample"]);
const FETCH_MS = 14 * 60 * 1000;

async function proxy(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  const endpoint = path.join("/");
  const jobPoll = /^jobs\/[a-f0-9]{32}$/.test(endpoint);
  if (!ALLOWED.has(endpoint) && !jobPoll) {
    return Response.json({ detail: "Not found" }, { status: 404 });
  }

  try {
    const headers = new Headers();
    const contentType = req.headers.get("content-type");
    if (contentType) headers.set("content-type", contentType);

    const init: RequestInit = {
      method: req.method,
      headers,
      cache: "no-store",
      signal: AbortSignal.timeout(FETCH_MS),
    };
    if (req.method !== "GET" && req.method !== "HEAD") {
      init.body = await req.arrayBuffer();
    }

    const res = await fetch(`${BACKEND_URL}/${endpoint}`, init);
    return new Response(res.body, {
      status: res.status,
      headers: {
        "Content-Type": res.headers.get("Content-Type") ?? "application/json",
      },
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return Response.json(
      {
        detail: `HAZOP backend is offline (${msg || "unreachable"}).`,
      },
      { status: 503 },
    );
  }
}

export { proxy as GET, proxy as POST };
