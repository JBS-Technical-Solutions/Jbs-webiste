import type { NextRequest } from "next/server";

/** Multipage OCR often runs longer than Node fetch's default 5 minute header wait. */
export const maxDuration = 900;
export const dynamic = "force-dynamic";

const BACKEND_URL = (process.env.PFD_EL_API_URL || "http://localhost:8000").replace(/\/$/, "");
const ALLOWED = new Set(["health", "generate"]);
/** Stay under Caddy's 15 minute reverse-proxy timeouts. */
const FETCH_MS = 14 * 60 * 1000;

type HttpAgent = object;

function longFetchAgent(): HttpAgent | undefined {
  const getBuiltin = (
    process as unknown as { getBuiltinModule?: (id: string) => unknown }
  ).getBuiltinModule;
  if (!getBuiltin) return undefined;
  const undici = getBuiltin("undici") as
    | {
        Agent?: new (opts: {
          connectTimeout: number;
          headersTimeout: number;
          bodyTimeout: number;
        }) => HttpAgent;
      }
    | undefined;
  if (!undici?.Agent) return undefined;
  return new undici.Agent({
    connectTimeout: 30_000,
    headersTimeout: FETCH_MS,
    bodyTimeout: FETCH_MS,
  });
}

const backendAgent = longFetchAgent();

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

    const init: RequestInit & { dispatcher?: HttpAgent } = {
      method: req.method,
      headers,
      cache: "no-store",
      signal: AbortSignal.timeout(FETCH_MS),
      ...(backendAgent ? { dispatcher: backendAgent } : {}),
    };
    if (req.method !== "GET" && req.method !== "HEAD") {
      init.body = await req.arrayBuffer();
    }

    const res = await fetch(`${BACKEND_URL}/${endpoint}`, init as RequestInit);
    return new Response(res.body, {
      status: res.status,
      headers: {
        "Content-Type": res.headers.get("Content-Type") ?? "application/json",
      },
    });
  } catch (err) {
    const cause =
      err instanceof Error && err.cause instanceof Error
        ? `${err.cause.name}: ${err.cause.message}`
        : "";
    const msg = `${err instanceof Error ? err.message : String(err)} ${cause}`.trim();
    const timedOut =
      (err instanceof Error &&
        (err.name === "TimeoutError" || err.name === "HeadersTimeoutError")) ||
      /timeout|aborted|AbortError|HeadersTimeout/i.test(msg);
    if (timedOut) {
      return Response.json(
        {
          detail:
            "PFD extract timed out (OCR can take several minutes). Retry with fewer pages, or try again.",
        },
        { status: 504 },
      );
    }
    // Worker crash / connection reset mid-OCR often surfaces as "fetch failed".
    const reset = /fetch failed|ECONNRESET|ECONNREFUSED|socket|network/i.test(msg);
    return Response.json(
      {
        detail: reset
          ? `PFD pipeline interrupted (${msg || "connection reset"}). The service is restarting — wait a few seconds and retry.`
          : `PFD equipment-list backend is offline (${msg || "unreachable"})`,
      },
      { status: 503 },
    );
  }
}

export { proxy as GET, proxy as POST };
