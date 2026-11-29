import { apiDownload } from "@/lib/api";

export const dynamic = "force-dynamic";

/** The spoken morning briefing, passed through with the session cookie (the API checks the role). Never cached. */
export async function GET() {
  const res = await apiDownload("/assistant/morning-briefing/audio");
  if (res === null) return new Response("API unavailable", { status: 503 });
  if (!res.ok) return new Response(null, { status: res.status });
  return new Response(res.body, {
    status: 200,
    headers: { "content-type": res.headers.get("content-type") ?? "audio/wav", "cache-control": "no-store" },
  });
}
