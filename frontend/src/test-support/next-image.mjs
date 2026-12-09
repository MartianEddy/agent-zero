import { createElement } from "react";
export default function Image(props) { const { src, alt, width, height } = props; return createElement("img", { src: typeof src === "string" ? src : "", alt, width, height, loading: "lazy" }); }
