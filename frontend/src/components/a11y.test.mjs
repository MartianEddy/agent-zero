import test from "node:test";
import assert from "node:assert/strict";

await import("../test-support/setup.mjs");
const { createElement: h } = await import("react");
const { renderToStaticMarkup } = await import("react-dom/server");
const { accessibilityProblems, eagerImages } = await import("../test-support/a11y.mjs");

const render = (Component, props = {}) => renderToStaticMarkup(h(Component, props));
const load = async (path) => (await import(path));

const investigation = { id: "11111111-1111-4111-8111-111111111111", reference: "AZ-TEST01", status: "RESEARCHING", input_type: "TEXT", current_stage: "RESEARCHING", created_at: new Date(Date.now() - 20_000).toISOString() };
const results = { sources: [{ id: "s1" }, { id: "s2" }, { id: "s3" }], evidence: [], search_traces: [] };

test("the checker itself catches an unnamed button, an unlabelled field and a missing alt", () => {
  assert.equal(accessibilityProblems('<button type="button"><svg aria-hidden="true"></svg></button>').length, 1);
  assert.equal(accessibilityProblems('<button aria-label="Close"><svg></svg></button>').length, 0);
  assert.equal(accessibilityProblems("<button>Go</button>").length, 0);
  assert.equal(accessibilityProblems('<input type="text" id="a">').length, 1);
  assert.equal(accessibilityProblems('<label for="a">Name</label><input type="text" id="a">').length, 0);
  assert.equal(accessibilityProblems('<img src="x.png">').length, 1);
  assert.equal(accessibilityProblems('<div id="a"></div><div id="a"></div>').length, 1);
  assert.equal(accessibilityProblems('<a>no href</a>').length, 0);
  assert.equal(accessibilityProblems('<a href="/x"><span aria-hidden="true">EN</span></a>').length, 1);
  assert.equal(eagerImages('<img src="x" alt="" loading="lazy"><img src="y" alt="">').length, 1);
});

{
  // The language store reads the browser, so server rendering is always English. Kiswahili has the same
  // keys and placeholders (checked in i18n.test.mjs), so a missing name there would show up as a missing key.
  test("key components have no unnamed controls, unlabelled fields or eager images", async () => {
    const { WaitingPanel } = await load("../components/case/WaitingPanel.tsx");
    const { FailurePanel } = await load("../components/case/FailurePanel.tsx");
    const { OutcomeBlock } = await load("../components/case/OutcomeBlock.tsx");
    const { NotChecked } = await load("../components/case/NotChecked.tsx");
    const { YouDecide } = await load("../components/case/YouDecide.tsx");
    const { ConfidencePanel } = await load("../components/case/ConfidencePanel.tsx");
    const { LanguageToggle } = await load("../components/site/LanguageToggle.tsx");
    const { IntakeGuidance } = await load("../components/intake/IntakeGuidance.tsx");
    const { SiteHeader } = await load("../components/site/SiteHeader.tsx");
    const { WorkspaceShell } = await load("../components/workspace/WorkspaceShell.tsx");

    const outputs = {
      waiting: render(WaitingPanel, { investigation, results }),
      waitingOffline: render(WaitingPanel, { investigation, results, offline: true }),
      failed: render(FailurePanel, { investigation: { ...investigation, status: "FAILED" }, results: null, retrying: false, onRetry() {} }),
      confirmed: render(OutcomeBlock, { status: "SUPPORTED", outcome: { code: "CONFIRMED_OFFICIAL", headline: "Confirmed by an official or reference source", why: "KNBS directly supports it.", nextStep: "Open the sources.", technical: false } }),
      technical: render(OutcomeBlock, { status: "INSUFFICIENT_EVIDENCE", outcome: { code: "SOURCES_NOT_READ", headline: "x", why: "y", nextStep: "z", technical: true }, canRetry: true, onRetry() {} }),
      notChecked: render(NotChecked, { failedProviders: ["exa"], unretrieved: 2, sourcesTotal: 4, sourcesRetrieved: 2 }),
      decide: render(YouDecide, { investigationId: investigation.id, reference: "AZ-TEST01", items: [{ claim: "c", headline: "h", why: "w" }], onOpenSources() {} }),
      confidence: render(ConfidencePanel, { finding: { id: "f", claim_id: "c", status: "SUPPORTED", statement: "s", evidence_ids: [], confidence_detail: { score: 72, drivers: [{ group: "knbs.or.ke", direction: "SUPPORTS", weight: 2, tier: "PRIMARY" }] } } }),
      toggle: render(LanguageToggle, {}),
      guidance: render(IntakeGuidance, { onExample() {} }),
      header: render(SiteHeader, {}),
      shell: render(WorkspaceShell, { children: h("h1", null, "Page") }),
    };
    for (const [name, html] of Object.entries(outputs)) {
      assert.deepEqual(accessibilityProblems(html), [], name);
      assert.deepEqual(eagerImages(html), [], `${name} images`);
    }
    // Landmarks and structure
    assert.match(outputs.shell, /<main id="content"/);
    assert.match(outputs.shell, /<nav[^>]*aria-label=/);
    assert.match(outputs.header, /<header/);
    assert.match(outputs.waiting, /role="status"/);
    assert.match(outputs.waiting, /<ol[^>]*aria-label=/);
    assert.match(outputs.failed, /role="alert"/);
  });
}

test("the waiting panel shows real stages in words, an honest expectation and the leave-the-page line with a link", async () => {
  const { WaitingPanel } = await load("../components/case/WaitingPanel.tsx");
  const html = render(WaitingPanel, { investigation, results });
  assert.match(html, /Found 3 sources/);
  assert.match(html, /Searching for sources/);
  assert.match(html, /usually takes under a minute/);
  assert.match(html, /You can leave this page\. Your result will be in My cases\./);
  assert.match(html, /href="\/investigations"/);
  assert.doesNotMatch(html, /\d+%/, "no percentage is ever shown");
  assert.match(html, /motion-safe:animate-calm-slide/);
  assert.match(html, /motion-reduce:/);
});

test("a technical outcome renders as a problem on our side with a retry, never as a verdict", async () => {
  const { OutcomeBlock } = await load("../components/case/OutcomeBlock.tsx");
  const html = render(OutcomeBlock, { status: "INSUFFICIENT_EVIDENCE", outcome: { code: "SOURCES_NOT_READ", headline: "I found pages but couldn't read them", why: "The pages did not load.", nextStep: "Try again.", technical: true }, canRetry: true, retrying: false, onRetry() {} });
  assert.match(html, /data-kind="technical"/);
  assert.match(html, /The problem is on our side/);
  assert.match(html, /Try the check again/);
  assert.doesNotMatch(html, /Not enough evidence|Confirmed|Contradicted/);
});

test("each result kind is labelled in words", async () => {
  const { OutcomeBlock } = await load("../components/case/OutcomeBlock.tsx");
  const cases = [["CONFIRMED_BY_SEVERAL", "SUPPORTED", "Confirmed"], ["REFUTED_OFFICIAL", "CONTRADICTED", "Contradicted"], ["PARTLY_TRUE", "PARTLY_TRUE", "Partly true"],
    ["SINGLE_CREDIBLE_REPORT", "INSUFFICIENT_EVIDENCE", "Reported, not confirmed"], ["NO_SOURCES_FOUND", "INSUFFICIENT_EVIDENCE", "Not enough evidence"], ["OPINION", "NOT_VERIFIABLE", "Opinion or prediction"]];
  for (const [code, status, label] of cases) {
    const html = render(OutcomeBlock, { status, outcome: { code, headline: "H", why: "W", nextStep: "N", technical: false } });
    assert.ok(html.includes(label), `${code} shows "${label}"`);
  }
});

test("the 'You decide' block never offers publish or approve, and hides the report button until the route exists", async () => {
  const { YouDecide } = await load("../components/case/YouDecide.tsx");
  const html = render(YouDecide, { investigationId: investigation.id, reference: "AZ-1", items: [{ claim: "c", headline: "h", why: "w" }], onOpenSources() {} });
  assert.match(html, /You decide/);
  assert.match(html, /Open the sources/);
  assert.match(html, /Copy a share text/);
  assert.doesNotMatch(html, /Download evidence report/, "hidden while the report route is unknown");
  assert.doesNotMatch(html, /Publish|Approve|Verified/i);
});

test("the result never shows the numeric range, only strength words and the score", async () => {
  const { ConfidencePanel } = await load("../components/case/ConfidencePanel.tsx");
  const html = render(ConfidencePanel, { finding: { id: "f", claim_id: "c", status: "SUPPORTED", statement: "s", evidence_ids: [], confidence_detail: { score: 72, interval: [0.31, 0.88], p_true: 0.7, drivers: [] } } });
  assert.match(html, /Moderate/);
  assert.match(html, />72</);
  assert.doesNotMatch(html, /Plausible range|31|88/);
  assert.match(html, /not proof/);
});

test("unread sources are named with a plain reason, and backend jargon is shown once in plain words", async () => {
  const { NotChecked } = await load("../components/case/NotChecked.tsx");
  const { EvidenceCard } = await load("../components/case/EvidenceTab.tsx");
  const html = render(NotChecked, {
    unopenedSources: [{ id: "u1", name: "example.org", url: "https://example.org/a", reasonKey: "src.fail.ACCESS_BLOCKED" }],
    unretrieved: 1, sourcesTotal: 2, sourcesRetrieved: 1,
    limitations: ["Source retrieval limit reached.", "The retrieved evidence does not meet the independent-source requirement for contradiction.; Only one independent source group provides relevant retrieved evidence."],
  });
  assert.match(html, /example\.org/);
  assert.match(html, /The site refused automated access/);
  assert.match(html, /Agent 0 reads a limited number of pages per check to keep results fast\./);
  assert.doesNotMatch(html, /\.;|retrieval limit reached/i);
  assert.equal((html.match(/Only one independent source has relevant evidence/g) ?? []).length, 1);
  assert.deepEqual(accessibilityProblems(html), []);

  const card = render(EvidenceCard, { item: { id: "e1", content: "Passage", method: "EXCERPT", limitations: "Deterministically selected claim-relevant passage; relevance and meaning still require review. Localization does not establish factual support.", origin: {}, claim_links: [], source: { id: "s", url: "https://nasa.gov/x" } } });
  assert.match(card, /Agent 0 picked this passage because it matches the claim/);
  assert.doesNotMatch(card, /Deterministically|Localization|still require review/);
});
