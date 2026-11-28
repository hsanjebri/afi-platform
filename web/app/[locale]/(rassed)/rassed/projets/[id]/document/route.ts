import { apiDownload } from "@/lib/api";
import { parseDraftId } from "@/lib/drafts";

export const dynamic = "force-dynamic";

const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

/**
 * The Word document of a draft, built by proc_drafts and marked « projet à valider » until a person validates it.
 * Passed through from the API with the session cookie, so the API checks the role; nothing else is added.
 */
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const id = parseDraftId((await params).id);
  if (id === null) return new Response("Not found", { status: 404 });
  const res = await apiDownload(`/drafts/${id}/document`);
  if (res === null) return new Response("API unavailable", { status: 503 });
  if (!res.ok) return new Response(null, { status: res.status });
  const headers = new Headers({ "content-type": res.headers.get("content-type") ?? DOCX, "cache-control": "no-store" });
  const disposition = res.headers.get("content-disposition");
  headers.set("content-disposition", disposition ?? `attachment; filename="projet-${id}.docx"`);
  return new Response(res.body, { status: 200, headers });
}
