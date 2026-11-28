import { apiGetBinary } from "@/lib/api";
import { parseDraftId, safeDisposition } from "@/lib/draft-download";

export const dynamic = "force-dynamic";

/** Word download of a draft: the browser asks the web server, which forwards the session to the API. */
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const id = parseDraftId((await params).id);
  if (id === null) return new Response(null, { status: 404 });
  const result = await apiGetBinary(`/drafts/${id}/document`);
  if (!result.ok) return new Response(null, { status: result.status || 502 });
  return new Response(result.body, {
    status: 200,
    headers: {
      "content-type": result.contentType,
      "content-disposition": safeDisposition(result.disposition),
      "cache-control": "no-store",
    },
  });
}
