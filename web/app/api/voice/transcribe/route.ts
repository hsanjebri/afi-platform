import { apiPostBytes } from "@/lib/api";
import { voiceRequestProblem, VOICE_MAX_BYTES } from "@/lib/voice-route";

export const dynamic = "force-dynamic";

/**
 * Push to talk (#61): the browser posts its clip here and the web server forwards it, with the session, to the
 * platform's POST /voice/transcribe. Same-origin only and a custom header, so another site cannot make the
 * browser send audio here. Nothing is logged or kept.
 */
export async function POST(request: Request) {
  const problem = voiceRequestProblem(request);
  if (problem) return new Response(null, { status: problem });
  const body = await request.arrayBuffer();
  if (body.byteLength === 0) return new Response(null, { status: 400 });
  if (body.byteLength > VOICE_MAX_BYTES) return new Response(null, { status: 413 });
  const consent = request.headers.get("x-voice-consent") ?? "";
  const result = await apiPostBytes<{ text: string; language: string | null; audio_ms: number }>(
    "/voice/transcribe",
    body,
    "audio/wav",
    { "x-voice-consent": consent },
  );
  if (!result.ok) return new Response(null, { status: result.status || 502 });
  return Response.json(result.data, { headers: { "cache-control": "no-store" } });
}
