/** Only same-site paths, so a crafted link cannot send someone to another site after login. */
export function safeNext(value: string | string[] | undefined, fallback = "/account"): string {
  const raw = Array.isArray(value) ? value[0] : value;
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\")) return fallback;
  return raw;
}
