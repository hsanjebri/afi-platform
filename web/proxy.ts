import createMiddleware from "next-intl/middleware";
import { NextResponse, type NextRequest } from "next/server";
import { routing } from "./i18n/routing";
import { SESSION_COOKIE } from "./lib/auth/cookie";
import { signInRedirect } from "./lib/gate";

const intl = createMiddleware(routing);

export default function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const to = signInRedirect(pathname, search, request.cookies.has(SESSION_COOKIE));
  if (to) return NextResponse.redirect(new URL(to, request.url));
  return intl(request);
}

export const config = {
  // Pages only (locale roots, console areas, sign-in, the bare invitation link); tests/proxy.test.ts keeps it in step with
  // the locales and areas. Next.js internals and static files never reach the proxy.
  matcher: ["/", "/(fr|ar|en|de|tr)/:path*", "/(rassed|dalila|admin|sign-in)/:path*", "/invitation"],
};
