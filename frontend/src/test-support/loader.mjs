// Node module hooks for tests: lets plain `node` import the project's .ts/.tsx files, resolves the
// "@/" alias, and replaces next/* modules with tiny stand-ins so components can be rendered on the
// server with react-dom/server. Test-only; nothing here ships.
import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve as resolvePath } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import ts from "typescript";

const SRC = resolvePath(dirname(fileURLToPath(import.meta.url)), "..");
const STUBS = {
  "next/link": new URL("./next-link.mjs", import.meta.url).href,
  "next/image": new URL("./next-image.mjs", import.meta.url).href,
  "next/navigation": new URL("./next-navigation.mjs", import.meta.url).href,
};
const EXTENSIONS = ["", ".tsx", ".ts", ".mjs", ".js", "/index.tsx", "/index.ts"];

function probe(base) {
  for (const ext of EXTENSIONS) {
    const file = base + ext;
    if (existsSync(file) && !file.endsWith("/") && /\.(tsx?|mjs|js)$/.test(file)) return pathToFileURL(file).href;
  }
  return null;
}

export async function resolve(specifier, context, next) {
  if (STUBS[specifier]) return { url: STUBS[specifier], shortCircuit: true };
  if (specifier.startsWith("@/")) {
    const url = probe(resolvePath(SRC, specifier.slice(2)));
    if (url) return { url, shortCircuit: true };
  }
  if (specifier.startsWith(".") && context.parentURL?.startsWith("file:")) {
    const url = probe(resolvePath(dirname(fileURLToPath(context.parentURL)), specifier));
    if (url) return { url, shortCircuit: true };
  }
  return next(specifier, context);
}

export async function load(url, context, next) {
  if (/\.tsx?$/.test(url) && url.startsWith("file:")) {
    const source = readFileSync(fileURLToPath(url), "utf8");
    const out = ts.transpileModule(source, { fileName: fileURLToPath(url), compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } });
    return { format: "module", source: out.outputText, shortCircuit: true };
  }
  return next(url, context);
}
