"""dalila_api: the integrator surface of Dalila — keys, domains, rate, REST/SSE and MCP.

One API key per integrator, issued by `modules.identity`, carrying its allowed host names, scopes and rate.
`authorize` checks the key, then the origin, then the scope, then the rate; every refusal carries a code the
HTTP/MCP adapters translate. Nothing here writes business data: the API only converses (BF18).
"""
