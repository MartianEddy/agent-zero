// A small accessibility checker for server-rendered HTML. It is not a replacement for axe or a
// screen reader. It catches the failures that are cheap to catch and expensive to ship: controls with
// no accessible name, images with no alt, form fields with no label, duplicate ids.

const decode = (text) => text.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#x27;/g, "'");

function attr(tag, name) {
  const m = tag.match(new RegExp(`\\s${name}=(?:"([^"]*)"|'([^']*)')`, "i"));
  return m ? decode(m[1] ?? m[2] ?? "") : null;
}
const hasAttr = (tag, name) => new RegExp(`\\s${name}(?=[\\s=>/])`, "i").test(tag);

/** Visible text plus screen-reader-only text; skips svg and aria-hidden elements. */
function textOf(html) {
  let s = html.replace(/<svg[\s\S]*?<\/svg>/gi, " ");
  s = s.replace(/<(span|div|p)\b[^>]*aria-hidden="true"[^>]*>[\s\S]*?<\/\1>/gi, " ");
  return decode(s.replace(/<img\b[^>]*\salt="([^"]*)"[^>]*>/gi, " $1 ").replace(/<[^>]+>/g, " ")).replace(/\s+/g, " ").trim();
}

function idText(html, id) {
  const m = html.match(new RegExp(`<([a-z0-9]+)\\b[^>]*\\sid="${id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}"[^>]*>([\\s\\S]*?)</\\1>`, "i"));
  return m ? textOf(m[2]) : "";
}

/** @returns {string[]} problems found, empty when clean */
export function accessibilityProblems(html) {
  const problems = [];
  const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]);
  for (const id of new Set(ids.filter((id, i) => ids.indexOf(id) !== i))) problems.push(`duplicate id "${id}"`);

  const pairs = [...html.matchAll(/<(button|a|select|textarea)\b([^>]*)>([\s\S]*?)<\/\1>/gi)];
  for (const m of pairs) {
    const [, tagName, attrs, inner] = m;
    const open = `<${tagName} ${attrs}>`;
    if (tagName.toLowerCase() === "a" && !hasAttr(open, "href")) continue;
    if (attr(open, "aria-hidden") === "true") continue;
    let name = (attr(open, "aria-label") ?? "").trim();
    if (!name && attr(open, "aria-labelledby")) name = attr(open, "aria-labelledby").split(/\s+/).map((id) => idText(html, id)).join(" ").trim();
    if (!name && (tagName === "select" || tagName === "textarea")) {
      const id = attr(open, "id");
      if (id && new RegExp(`<label\\b[^>]*\\sfor="${id}"`).test(html)) name = "label";
    }
    if (!name && tagName !== "select" && tagName !== "textarea") name = textOf(inner);
    if (!name) problems.push(`<${tagName.toLowerCase()}> has no accessible name: ${open.slice(0, 90)}`);
  }
  for (const m of html.matchAll(/<input\b([^>]*)>/gi)) {
    const open = `<input ${m[1]}>`;
    const type = (attr(open, "type") ?? "text").toLowerCase();
    if (["hidden", "submit", "button"].includes(type)) continue;
    const id = attr(open, "id");
    const labelled = (attr(open, "aria-label") ?? "").trim() || attr(open, "aria-labelledby") || (id && new RegExp(`<label\\b[^>]*\\sfor="${id}"`).test(html));
    if (!labelled) problems.push(`<input> has no label: ${open.slice(0, 90)}`);
  }
  for (const m of html.matchAll(/<img\b([^>]*)>/gi)) if (!hasAttr(`<img ${m[1]}>`, "alt")) problems.push(`<img> has no alt: ${m[0].slice(0, 90)}`);
  for (const m of html.matchAll(/<(\w+)\b([^>]*\srole="button"[^>]*)>([\s\S]*?)<\/\1>/gi)) {
    const open = `<${m[1]} ${m[2]}>`;
    if (!(attr(open, "aria-label") ?? "").trim() && !textOf(m[3])) problems.push(`role=button has no accessible name: ${open.slice(0, 90)}`);
  }
  return problems;
}

/** Lazy-loading check for images in rendered markup. */
export function eagerImages(html) {
  return [...html.matchAll(/<img\b([^>]*)>/gi)].filter((m) => !/\sloading="lazy"/i.test(m[1])).map((m) => m[0].slice(0, 90));
}
