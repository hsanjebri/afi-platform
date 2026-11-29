export type Call = { url: string; init: RequestInit };

/** A fake fetch that records each call and answers with the next scripted response (or throws it). */
export function scriptedFetch(...answers: Array<Response | Error>) {
  const calls: Call[] = [];
  const fetchImpl = (async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init: init ?? {} });
    const next = answers.shift();
    if (next === undefined) throw new Error("unexpected call");
    if (next instanceof Error) throw next;
    return next;
  }) as unknown as typeof fetch;
  return { fetchImpl, calls };
}

export const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

export const emptyResponse = (status: number) => new Response(null, { status });
