import { randomBytes } from "node:crypto";
import { cookies, headers as requestHeaders } from "next/headers";
import { backendUrl } from "@/lib/backend-url";

// Each browser gets a random, httpOnly identifier; the API derives the case owner from
// it, so a browser only sees its own cases. The proxy secret proves the request came
// from this server, so the public API does not answer anyone who calls it directly.
const CLIENT_COOKIE = "az_client";
const CLIENT_TOKEN = /^[A-Za-z0-9_-]{32,128}$/;
const ONE_YEAR_SECONDS = 60 * 60 * 24 * 365;

async function clientToken(): Promise<string> {
  const jar = await cookies();
  const existing = jar.get(CLIENT_COOKIE)?.value;
  if (existing && CLIENT_TOKEN.test(existing)) return existing;
  const token = randomBytes(32).toString("base64url");
  try {
    jar.set(CLIENT_COOKIE, token, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: ONE_YEAR_SECONDS,
    });
  } catch {
    // Page renders cannot set cookies (only route handlers can). The token then lasts for
    // this request only, which is enough for reading pages; the next API call stores one.
  }
  return token;
}

export const SESSION_COOKIE = "az_session";

export async function backendFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("x-agent-zero-client", await clientToken());
  // Lets the API throttle wrong login codes per address as well as per browser.
  const forwarded = (await requestHeaders()).get("x-forwarded-for")?.split(",")[0]?.trim();
  if (forwarded) headers.set("x-agent-zero-client-ip", forwarded);
  const session = (await cookies()).get(SESSION_COOKIE)?.value;
  if (session) headers.set("x-agent-zero-session", session);
  const secret = process.env.AGENT_ZERO_PROXY_SECRET?.trim();
  if (secret) headers.set("x-agent-zero-proxy", secret);
  return fetch(`${backendUrl}${path}`, { ...init, headers });
}
