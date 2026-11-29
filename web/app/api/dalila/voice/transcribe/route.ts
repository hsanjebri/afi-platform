import { apiPostBytes } from "@/lib/api";
import { VOICE_MAX_BYTES, visitorVoiceProblem } from "@/lib/voice-route";

export const dynamic = "force-dynamic";

/**
 * Dalila by voice (#34): a visitor's clip, forwarded to the platform's public POST /voice/visitor/transcribe with
 * the device id. Same-origin only and custom headers, so another site cannot make a browser send audio here.
 */
export async function POST(request: Request) {
  const problem = visitorVoiceProblem(request);
  if (problem) return new Response(null, { status: problem });
  const body = await request.arrayBuffer();
  if (body.byteLength === 0) return new Response(null, { status: 400 });
  if (body.byteLength > VOICE_MAX_BYTES) return new Response(null, { status: 413 });
  const result = await apiPostBytes<{ text: string; language: string | null; audio_ms: number }>(
    "/voice/visitor/transcribe",
    body,
    "audio/wav",
    {
      "x-voice-consent": request.headers.get("x-voice-consent") ?? "",
      "x-device-id": request.headers.get("x-device-id") ?? "",
    },
  );
  if (!result.ok) return new Response(null, { status: result.status || 502 });
  return Response.json(result.data, { headers: { "cache-control": "no-store" } });
}
