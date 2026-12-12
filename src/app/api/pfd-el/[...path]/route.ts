import type { NextRequest } from "next/server";

export const maxDuration = 300;
export const dynamic = "force-dynamic";

const BACKEND_URL = (process.env.PFD_EL_API_URL || "http://localhost:8000").replace(/\/$/, "");
const ALLOWED = new Set(["health", "generate"]);
/** OCR + multipage extract can run several minutes; keep under maxDuration. */
const FETCH_MS = endpointTimeoutMs();

function endpointTimeoutMs() {
  return 280_000;
}

async function proxy(req: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  const endpoint = path.join("/");
  if (!ALLOWED.has(endpoint)) {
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
    const timedOut =
      (err instanceof Error && err.name === "TimeoutError") ||
      /timeout|aborted|AbortError/i.test(msg);
    if (timedOut) {
      return Response.json(
        {
          detail:
            "PFD extract timed out (OCR can take several minutes). Retry with fewer pages, or try again.",
        },
        { status: 504 },
      );
    }
    return Response.json(
      {
        detail: `PFD equipment-list backend is offline (${msg || "unreachable"})`,
      },
      { status: 503 },
    );
  }
}

export { proxy as GET, proxy as POST };
