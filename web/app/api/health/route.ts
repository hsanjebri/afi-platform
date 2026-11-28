export const dynamic = "force-dynamic";

/** Liveness of the web container: ready only when the API itself answers ready. No detail is returned. */
export async function GET() {
  try {
    const response = await fetch(`${process.env.API_URL ?? "http://localhost:8000"}/ready`, {
      cache: "no-store",
      signal: AbortSignal.timeout(2000),
    });
    if (response.status === 200) return Response.json({ status: "ok", api: "ready" });
  } catch {
    // an unreachable or slow API is simply not ready
  }
  return Response.json({ status: "unavailable", api: "not_ready" }, { status: 503 });
}
