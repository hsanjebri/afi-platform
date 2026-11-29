import { apiGetBinary } from "@/lib/api";

export const dynamic = "force-dynamic";

const MAX_ID = 2 ** 31 - 1;
const LANGUAGES = new Set(["fr", "ar", "en"]);
const DEFAULT_DISPOSITION = 'attachment; filename="study.pdf"';
const SAFE_DISPOSITION = /^attachment; filename="[A-Za-z0-9._-]+"$/;

/** The project study PDF of a lot: the browser asks the web server, which forwards the session to the API. */
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const rawLot = params.get("lot_id") ?? "";
  const lang = params.get("lang") ?? "";
  const lotId = /^[0-9]+$/.test(rawLot) ? Number(rawLot) : 0;
  if (lotId < 1 || lotId > MAX_ID || !LANGUAGES.has(lang)) return new Response(null, { status: 422 });

  const result = await apiGetBinary(`/dalila/study?lot_id=${lotId}&lang=${lang}`);
  if (!result.ok) return new Response(null, { status: result.status === 404 ? 404 : 503 });
  const disposition = result.disposition !== null && SAFE_DISPOSITION.test(result.disposition);
  return new Response(result.body, {
    status: 200,
    headers: {
      "content-type": result.contentType,
      "content-disposition": disposition ? (result.disposition as string) : DEFAULT_DISPOSITION,
      "cache-control": "no-store",
    },
  });
}
