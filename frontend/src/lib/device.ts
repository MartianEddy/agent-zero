/** A short, readable name for a browser, such as "Chrome on Android". */
export function describeDevice(userAgent: string | null): string {
  if (!userAgent) return "Unknown device";
  const browser =
    /Edg\//.test(userAgent) ? "Edge" :
    /OPR\/|Opera/.test(userAgent) ? "Opera" :
    /Firefox\//.test(userAgent) ? "Firefox" :
    /Chrome\/|CriOS\//.test(userAgent) ? "Chrome" :
    /Safari\//.test(userAgent) ? "Safari" : "Browser";
  const system =
    /Android/.test(userAgent) ? "Android" :
    /iPhone|iPad|iPod/.test(userAgent) ? "iOS" :
    /Windows/.test(userAgent) ? "Windows" :
    /Mac OS X|Macintosh/.test(userAgent) ? "macOS" :
    /Linux/.test(userAgent) ? "Linux" : null;
  return system ? `${browser} on ${system}` : browser;
}
