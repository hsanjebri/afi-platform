import { apiPostBinary } from "@/lib/api";
import { MAX_TURN_BYTES } from "@/lib/voice-turn";

export const dynamic = "force-dynamic";

const NO_STORE = { "cache-control": "no-store" };

/**
 * The Director General's push-to-talk turn (#61): the browser sends the WAV to this web server only, which forwards it
 * with the session to the platform. The audio is neither kept nor logged here, and nothing is cached.
 * MAX_TURN_BYTES equals the platform's `max_turn_bytes()` (tests/voice-turn.test.ts keeps them in step).
 */
export async function POST(request: Request) {
  const declared = Number(request.headers.get("content-length"));
  if (Number.isFinite(declared) && declared > MAX_TURN_BYTES) return new Response(null, { status: 413, headers: NO_STORE });
  const body = await request.arrayBuffer();
  if (body.byteLength > MAX_TURN_BYTES) return new Response(null, { status: 413, headers: NO_STORE });
  const result = await apiPostBinary<unknown>(
    "/voice/turns",
    body,
    request.headers.get("content-type") ?? "application/octet-stream",
    { "x-voice-notice": request.headers.get("x-voice-notice") ?? "" },
  );
  if (!result.ok) return new Response(null, { status: result.status || 502, headers: NO_STORE });
  return Response.json(result.data, { status: 200, headers: NO_STORE });
}
