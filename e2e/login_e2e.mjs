// Browser end-to-end check of phone-number sign-in: real Chrome, a production build of the
// web app, the real API and the local PostgreSQL database. Meta's message endpoint is a
// small local fake that records what would have been sent to WhatsApp. Turnstile uses
// Cloudflare's published always-pass test keys, so the real widget and the real server-side
// verification run without a human.
//
// Prerequisites: local Postgres at head (`alembic upgrade head`) and a frontend build made with
//   NEXT_PUBLIC_TURNSTILE_SITE_KEY=1x00000000000000000000AA npm run build
// Run:  cd e2e && npm run login        (CHROME_PATH overrides /usr/bin/google-chrome)
// It creates one test case per run in the local database (delete it by reference afterwards)
// and deletes the accounts it creates (deleted accounts remain as disabled rows).

import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { randomBytes } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";
import puppeteer from "puppeteer-core";

const ROOT = new URL("../", import.meta.url).pathname;
const WEB_PORT = 3201;
const API_PORT = 18001;
const GRAPH_PORT = 19998;
const BASE = `http://127.0.0.1:${WEB_PORT}`;
const PHONE_LOCAL = "0712 345 678";
const PHONE_DIGITS = "254712345678";
const results = [];
const check = (name, ok, detail = "") => results.push({ name, ok: Boolean(ok), detail });

const sent = [];
const graph = createServer((req, res) => {
  let body = "";
  req.on("data", (chunk) => (body += chunk));
  req.on("end", () => {
    try { sent.push(JSON.parse(body)); } catch { /* ignore */ }
    res.writeHead(200, { "content-type": "application/json" });
    res.end('{"messages":[{"id":"wamid.fake"}]}');
  });
});
await new Promise((resolve) => graph.listen(GRAPH_PORT, "127.0.0.1", resolve));

async function waitFor(url, tries = 80) {
  for (let i = 0; i < tries; i += 1) {
    try { if ((await fetch(url)).status < 500) return true; } catch { /* not up yet */ }
    await sleep(500);
  }
  return false;
}

const secret = "e2e-proxy-" + randomBytes(8).toString("hex");
const apiEnv = {
  ...process.env,
  ACCOUNTS_ENABLED: "true",
  WEB_PROXY_SECRET: secret,
  WHATSAPP_IDENTITY_KEY: randomBytes(24).toString("hex"),
  WHATSAPP_ACCESS_TOKEN: "dummy",
  WHATSAPP_APP_SECRET: "dummy",
  WHATSAPP_VERIFY_TOKEN: "dummy",
  WHATSAPP_PHONE_NUMBER_ID: "123456",
  WHATSAPP_GRAPH_BASE_URL: `http://127.0.0.1:${GRAPH_PORT}`,
  WHATSAPP_LOGIN_TEMPLATE: "login_code",
  TURNSTILE_SECRET_KEY: "1x0000000000000000000000000000000AA",
};
const api = spawn(`${ROOT}backend/.venv/bin/uvicorn`, ["app.main:app", "--port", String(API_PORT), "--host", "127.0.0.1"], {
  cwd: `${ROOT}backend`, env: apiEnv, stdio: "ignore",
});
const web = spawn("node_modules/.bin/next", ["start", "-p", String(WEB_PORT), "-H", "127.0.0.1"], {
  cwd: `${ROOT}frontend`,
  env: { ...process.env, AGENT_ZERO_API_URL: `http://127.0.0.1:${API_PORT}`, AGENT_ZERO_PROXY_SECRET: secret },
  stdio: "ignore",
});

let browser;
try {
  if (!(await waitFor(`http://127.0.0.1:${API_PORT}/openapi.json`)) || !(await waitFor(`${BASE}/login`))) {
    throw new Error("The API or the web server did not start.");
  }
  browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH ?? "/usr/bin/google-chrome",
    headless: true,
    args: ["--no-sandbox", "--disable-gpu"],
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 1100, height: 900 });
  const text = () => page.evaluate(() => document.body.innerText);
  const waitText = (needle, timeout = 15000) =>
    page.waitForFunction((n) => document.body.innerText.includes(n), { timeout }, needle).then(() => true, () => false);
  const waitPath = (path, timeout = 15000) =>
    page.waitForFunction((p) => location.pathname === p, { timeout }, path).then(() => true, () => false);
  const buttonDisabled = (label) =>
    page.evaluate((l) => [...document.querySelectorAll("button")].find((b) => b.innerText.includes(l))?.disabled, label);
  const clickButton = (label) =>
    page.evaluate((l) => [...document.querySelectorAll("button")].find((b) => b.innerText.includes(l))?.click(), label);
  const lastCode = () => {
    const message = sent.at(-1);
    if (!message) return null;
    if (message.type === "template") return message.template.components[0].parameters[0].text;
    return /\b(\d{6})\b/.exec(message.text?.body ?? "")?.[1] ?? null;
  };

  // 1. A first-time visitor sees the form, with the new wording.
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle0" });
  let body = await text();
  check("login page shows the form", body.includes("Sign in to Agent 0") && body.includes("WhatsApp number"));
  check("wording explains what happens", body.includes("6-digit code") && body.includes("account is created the first time"));
  check("old password wording is gone", !/no password|one-time code/i.test(body));
  check("header offers Sign in", await page.waitForFunction(() => [...document.querySelectorAll("header a")].some((a) => a.innerText.includes("Sign in")), { timeout: 8000 }).then(() => true, () => false));
  check("Send code is disabled with no number", await buttonDisabled("Send code"));

  // 1b. A case made before signing in, as an anonymous visitor.
  const makeCase = () => page.evaluate(async () => {
    const r = await fetch("/api/investigations", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ input_type: "TEXT", content: "Nairobi is the capital of Kenya." }) });
    return r.status;
  });
  const historyIds = () => page.evaluate(async () => (await (await fetch("/api/investigations/history")).json()).map((c) => c.id));
  check("an anonymous visitor can start a case", (await makeCase()) === 202);
  const anonymousIds = await historyIds();
  check("and sees it in their history", anonymousIds.length === 1);

  // 2. Number validation.
  await page.type('input[type="tel"]', "123");
  check("a short number is flagged", (await text()).includes("Enter the full number"));
  check("Send code stays disabled for a bad number", await buttonDisabled("Send code"));
  await page.click('input[type="tel"]', { clickCount: 3 });
  await page.keyboard.press("Backspace");
  await page.type('input[type="tel"]', "0712345678");
  check("number is formatted as you type", (await page.$eval('input[type="tel"]', (el) => el.value)).replace(/\s/g, "") === "0712345678" && (await page.$eval('input[type="tel"]', (el) => el.value)).includes(" "));

  // 3. Turnstile runs, then Send code enables.
  const enabled = await page.waitForFunction(
    () => { const b = [...document.querySelectorAll("button")].find((x) => x.innerText.includes("Send code")); return b && !b.disabled; },
    { timeout: 20000 },
  ).then(() => true, () => false);
  check("Turnstile passes and Send code enables", enabled);
  await clickButton("Send code");
  check("moves to the code step", await waitText("We sent a 6-digit code to"));
  body = await text();
  check("code step names the number and expiry", body.includes("+254 712 345678") && body.includes("expires in 5 minutes"));
  await sleep(500);
  const message = sent.at(-1);
  check("the code went to WhatsApp, to the normalised number", message?.to === PHONE_DIGITS);
  check("it used the approved template with a copy-code button", message?.type === "template" && message.template.name === "login_code" && message.template.components[1]?.sub_type === "url");
  const code = lastCode();
  check("the code is 6 digits", /^\d{6}$/.test(code ?? ""));
  check("resend is locked for a minute", (await text()).includes("Resend in"));

  // 4. Wrong code, then the right one (auto-submits at 6 digits).
  await page.type('input[autocomplete="one-time-code"]', code === "000000" ? "111111" : "000000");
  check("a wrong code shows a clear message", await waitText("didn’t work"));
  await page.click('input[autocomplete="one-time-code"]', { clickCount: 3 });
  await page.keyboard.press("Backspace");
  await page.type('input[autocomplete="one-time-code"]', code);
  check("the right code signs in and opens the account page", await waitPath("/account"));
  body = await text();
  check("account page shows the number hint and this device", body.includes("678") && body.includes("This device") && /Chrome on Linux/.test(body));
  check("session cookie is httpOnly and hidden from scripts", !(await page.evaluate(() => document.cookie)).includes("az_session") && (await page.cookies()).some((c) => c.name === "az_session" && c.httpOnly));
  check("header now shows Account", await page.waitForFunction(() => [...document.querySelectorAll("header a")].some((a) => a.innerText.includes("Account")), { timeout: 8000 }).then(() => true, () => false));
  check("the earlier anonymous case now belongs to the account", JSON.stringify(await historyIds()) === JSON.stringify(anonymousIds));
  await page.setViewport({ width: 390, height: 844 });
  await page.screenshot({ path: "/tmp/e2e-account-mobile.png" });
  await page.setViewport({ width: 1100, height: 900 });

  // 5. The session survives a reload; visiting /login while signed in goes to the account.
  await page.reload({ waitUntil: "networkidle0" });
  check("still signed in after reload", (await text()).includes("Your account"));
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle0" });
  check("/login redirects to the account when signed in", await waitPath("/account"));

  // 6. Sign out.
  await clickButton("Sign out");
  check("sign out returns to the home page", await waitPath("/"));
  check("signed out, the browser no longer sees the account's case", (await historyIds()).length === 0);
  await page.goto(`${BASE}/account`, { waitUntil: "networkidle0" });
  check("account page now asks for sign-in", new URL(page.url()).pathname === "/login" && page.url().includes("next=%2Faccount"));

  // 7. The chat fallback is reachable and returns.
  await clickButton("Can’t get a code here");
  check("chat fallback explains the LOGIN steps", await waitText("Get a code by messaging Agent 0") && (await text()).includes("8-character code"));
  await clickButton("Back to phone number sign-in");
  check("can go back to the phone form", await waitText("We’ll send the code to this number"));

  // 8. Sign in again and delete the account.
  sent.length = 0;
  await page.type('input[type="tel"]', "0712345678");
  await page.waitForFunction(() => { const b = [...document.querySelectorAll("button")].find((x) => x.innerText.includes("Send code")); return b && !b.disabled; }, { timeout: 20000 });
  await clickButton("Send code");
  await waitText("We sent a 6-digit code to");
  await sleep(500);
  await page.type('input[autocomplete="one-time-code"]', lastCode());
  check("second sign-in works", await waitPath("/account"));
  check("the case is back after signing in again", JSON.stringify(await historyIds()) === JSON.stringify(anonymousIds));
  await clickButton("Delete my account");
  await page.type("#confirm-delete", "DELETE");
  await clickButton("Delete account");
  check("deleting the account returns home", await waitPath("/"));
  await page.goto(`${BASE}/account`, { waitUntil: "networkidle0" });
  check("a deleted account cannot be opened", new URL(page.url()).pathname === "/login");
} catch (error) {
  check("script ran to the end", false, String(error?.stack ?? error));
} finally {
  await browser?.close();
  web.kill();
  api.kill();
  graph.close();
}

const failed = results.filter((r) => !r.ok);
for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.ok || !r.detail ? "" : `\n      ${r.detail}`}`);
console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
process.exit(failed.length ? 1 : 0);
