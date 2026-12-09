import { createElement } from "react";
export default function Link(props) { const { href, children, className, ...aria } = props; return createElement("a", { href: typeof href === "string" ? href : String(href?.pathname ?? "#"), className, "aria-label": aria["aria-label"], "aria-current": aria["aria-current"] }, children); }
