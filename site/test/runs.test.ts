// The figure-gap measurement (visual spec 3.12, 4.2, 6.3). Expected values
// are worked out by hand: the geometry of test/fixtures/runs-page.html is in
// runs-page.json (scripts/check-runs.mjs checks the browser measures the
// same), and the runs below are computed from it by hand. The exempt-run
// rows and the enforced scope are typed from the spec's table in 3.12 and
// the scope list in 4.2.
import { readFileSync } from 'node:fs';
import { slug } from 'github-slugger';
import { describe, expect, it } from 'vitest';
import { assertMeasured, nearAnnotation, nearLines, reportLines, standardUrlFrom, summarise } from '../scripts/check-runs.mjs';
import { loadVersions } from '../src/data/versions';
import { currentStandardText } from '../src/lib/spec-figures';
import {
  CURRENT_STANDARD,
  EXEMPT_RUNS,
  exemptRunsFor,
  isEnforced,
  longestRun,
  measureRuns,
  pageMatches,
  RUN_LIMIT_VH,
  RUN_MARGIN_PX,
  RUN_VIEWPORT,
  runHeadings,
  type Heading,
  type PageGeometry,
} from '../src/lib/runs';

const fixture = JSON.parse(readFileSync('test/fixtures/runs-page.json', 'utf8')) as { geometry: PageGeometry; headings: Heading[] };

/**
 * `text` with its HTML comments cut out, read once from left to right: a
 * comment runs from `<!--` to the next `-->` or `--!>`, and one left open
 * runs to the end. It checks Markdown the repository holds, and whatever
 * remains counts as text, so a cut never hides anything from the check.
 */
function withoutComments(text: string): string {
  let kept = '';
  let at = 0;
  for (;;) {
    const open = text.indexOf('<!--', at);
    if (open < 0) return kept + text.slice(at);
    kept += text.slice(at, open);
    const ends = [text.indexOf('-->', open + 4), text.indexOf('--!>', open + 4)].filter((i) => i >= 0);
    if (ends.length === 0) return kept;
    const end = Math.min(...ends);
    at = end + (text.startsWith('--!>', end) ? 4 : 3);
  }
}

describe('withoutComments', () => {
  it('cuts comments on one line or several, and one left open', () => {
    expect(withoutComments('a<!-- x -->b')).toBe('ab');
    expect(withoutComments('a<!-- x\ny -->b\nc')).toBe('ab\nc');
    expect(withoutComments('a<!-- x --!>b')).toBe('ab');
    expect(withoutComments('a<!-- x')).toBe('a');
    // Text either side of a cut stays text, even where it spells a comment.
    expect(withoutComments('<!<!-- x -->-- y -->')).toBe('<!-- y -->');
  });
});

describe('measureRuns on the fixture page', () => {
  const runs = measureRuns(fixture.geometry);

  it('finds the runs before, between and after the two counted figures', () => {
    // Body 100..8450 (the closed details under #code adds its 50px summary; #short adds 400px); figures 1100..1400 and 6200..6300.
    expect(runs.map((r) => [r.top, r.bottom, r.height])).toEqual([
      [100, 1100, 1000],
      [1400, 6200, 4800],
      [6300, 8450, 2150],
    ]);
  });

  it('subtracts the exempt sections each run crosses', () => {
    // #notes 1400..4050 lies inside the second run: 4800 - 2650 = 2150.
    // The open example 6500..7650 under #code lies inside the third: 2150 - 1150 = 1000.
    expect(runs.map((r) => [r.exempt, r.net, r.labels])).toEqual([
      [0, 1000, []],
      [2650, 2150, ['#notes (a)']],
      [1150, 1000, ['#code (b)']],
    ]);
    expect(longestRun(runs)?.net).toBe(2150);
  });

  it('merges overlapping figures, clips to the body and counts overlapping exempt sections once', () => {
    const page: PageGeometry = {
      body: { top: 0, bottom: 1000 },
      figures: [
        { top: -50, bottom: 100 },
        { top: 400, bottom: 600 },
        { top: 500, bottom: 700 },
      ],
      exempt: [
        { label: 'a', top: 150, bottom: 300 },
        { label: 'b', top: 250, bottom: 350 },
        { label: 'c', top: 950, bottom: 1200 },
      ],
    };
    // Runs: 100..400 (exempt 150..350 = 200) and 700..1000 (exempt 950..1000 = 50).
    expect(measureRuns(page).map((r) => [r.top, r.bottom, r.exempt, r.net])).toEqual([
      [100, 400, 200, 100],
      [700, 1000, 50, 250],
    ]);
  });

  it('names the headings each run starts and ends under', () => {
    // Run 100..1100 starts above every heading; 1400..6200 starts at #notes
    // (a heading at the run's top counts) and ends under #after (4050);
    // 6300..8450 starts under #after and ends under #short (8050).
    expect(runs.map((r) => runHeadings(r, fixture.headings))).toEqual([
      { from: null, to: null },
      { from: 'notes', to: 'after' },
      { from: 'after', to: 'short' },
    ]);
    // A heading exactly at the run's bottom opens the next section, not this one.
    expect(runHeadings({ top: 1400, bottom: 3450 }, fixture.headings)).toEqual({ from: 'notes', to: 'notes' });
  });

  it('treats a page with no figure as one run', () => {
    const r = measureRuns({ body: { top: 10, bottom: 20 }, figures: [], exempt: [] });
    expect(r.map((x) => x.height)).toEqual([10]);
  });
});

describe('exempt runs and scope', () => {
  it('matches pages by URL, by one-segment pattern and by template', () => {
    expect(pageMatches('/spec/1.1.0/', '/spec/1.1.0/', 'spec')).toBe(true);
    expect(pageMatches('/spec/1.1.0/', '/spec/1x1x0/', 'spec')).toBe(false);
    expect(pageMatches('/rfcs/*/', '/rfcs/0002/', 'rfc')).toBe(true);
    expect(pageMatches('/rfcs/*/', '/rfcs/proposals/oasf-safety-extensions/', 'rfc')).toBe(false);
    expect(pageMatches('template:domain', '/domains/vision/', 'domain')).toBe(true);
    expect(pageMatches('template:domain', '/domains/', 'domains-index')).toBe(false);
  });

  it('seeds every row of the spec 3.12 table', () => {
    const rows = (page: string) => EXEMPT_RUNS.filter((e) => e.page === page).map((e) => `${e.anchor}:${e.category}`);
    expect(rows(CURRENT_STANDARD)).toEqual([
      '13-references:c',
      'appendix-a-layer-reference:c',
      'appendix-b-reserved-identifiers:c',
      'appendix-c-changes-from-100:c',
      'appendix-d-changes-from-110:c',
      // Not in the spec's table: added at integration, read from
      // STANDARD-v1.2.0.md (§9.8 and §11.7 are reference tables), and in
      // review (§1.1, a reference list as §13.1 is).
      '98-diagnostic-format:c',
      '117-artifacts-of-this-version:c',
      '11-normative-references:c',
    ]);
    expect(rows('/start/overview/')).toEqual([
      'why-this-matters:a',
      'quick-start:b',
      'claude-agent-sdk-integration:b',
      'installation:b',
      'validation:b',
      'license:c',
      'citation:c',
      'contributing:c',
      // Not in the spec's table: added at integration, read from README.md
      // (five tables of document links).
      'documentation:a',
    ]);
    expect(rows('/guides/claude-agent-sdk/')).toEqual([
      'quick-start:b',
      'using-groundedclient:b',
      'using-wrap_options-low-level:b',
      'configuration-options:b',
      'using-with-capability-skills:b',
      // Not in the spec's table: added at integration, read from
      // docs/integrations/claude_agent_sdk.md (each section is code fences
      // with a one-line lead-in).
      'structured-output:b',
      'budget-enforcement:b',
      'evidence-anchors:b',
      // Each a single fence (Creating Checkpoints) or a fence with a
      // one-line lead-in (Consuming Checkpoints).
      'creating-checkpoints:b',
      'consuming-checkpoints:b',
      'validation:b',
      'troubleshooting:b',
      'api-reference:b',
    ]);
    // Added at integration: rollback's Intent.
    // WORKFLOW_PATTERNS' skill template, one SKILL.md fence.
    expect(rows('/workflows/patterns/')).toEqual(['implementing-patterns-as-skills:b']);
    // A skill's Live Context: the shell commands run as the skill loads.
    expect(rows('template:capability')).toEqual(['examples:b', 'live-context:b']);
    expect(rows('/capabilities/rollback/')).toEqual(['intent:a']);
    expect(rows('template:domain')).toEqual(['customization-guide:b', 'integration-examples:b']);
    expect(EXEMPT_RUNS.find((e) => e.page === 'template:capability')?.extent).toBe('open-first-example');
    expect(exemptRunsFor('/rfcs/0001/', 'rfc').map((e) => e.anchor)).toEqual(['*']);
    expect(exemptRunsFor('/compliance/eu-ai-act/', 'prose').map((e) => e.anchor)).toEqual(['reading-order', 'document-register']);
  });

  it('enforces the generated templates and the four named pages, and only reports the rest', () => {
    for (const t of ['home', 'capability', 'layer', 'workflow', 'domain', 'edge-types', 'diagnostics']) expect(isEnforced('/x/', t), t).toBe(true);
    // The current Standard's page, from the versions data: the newest spec/STANDARD-v*.md.
    const current = `/spec/${loadVersions().standard.current.version}/`;
    for (const u of [current, '/start/overview/', '/workflows/patterns/', '/guides/claude-agent-sdk/']) expect(isEnforced(u, 'prose', current), u).toBe(true);
    for (const u of ['/background/grounded-agency/', '/background/whitepaper/', '/guides/modality-handling/', '/rfcs/proposals/oasf-safety-extensions/', '/spec/1.0.0/']) {
      expect(isEnforced(u, u === '/spec/1.0.0/' ? 'spec' : 'prose', current), u).toBe(false);
    }
    // Which version is current is not typed here: a later Standard moves the enforced page with it.
    expect(isEnforced('/spec/9.9.9/', 'spec', '/spec/9.9.9/')).toBe(true);
    expect(isEnforced(current, 'spec', '/spec/9.9.9/')).toBe(false);
  });

  it('exempts a section of the current Standard as unwritten only while it holds no text', () => {
    // Only its subheadings, one-line comments (the owner's), blank lines and
    // thematic breaks: once the section has text its entry goes, and its run
    // is measured.
    const { source, text } = currentStandardText();
    const lines = text.split('\n');
    const heading = (l: string) => /^(#{1,6})\s+(.*?)\s*$/.exec(l);
    const unwritten = EXEMPT_RUNS.filter((e) => e.unwritten);
    for (const e of unwritten) {
      expect([e.page, e.category], e.anchor).toEqual([CURRENT_STANDARD, 'a']);
      const start = lines.findIndex((l) => heading(l) !== null && slug(heading(l)![2]!) === e.anchor);
      expect(start, `${source}: no heading #${e.anchor}`).toBeGreaterThanOrEqual(0);
      const level = heading(lines[start]!)![1]!.length;
      const section: string[] = [];
      for (const l of lines.slice(start + 1)) {
        const h = heading(l);
        if (h !== null && h[1]!.length <= level) break;
        if (h === null) section.push(l);
      }
      // Comments (on one line or several), blank lines and thematic breaks
      // are not text.
      const body = withoutComments(section.join('\n'))
        .split('\n')
        .filter((l) => !/^\s*$|^---\s*$/.test(l));
      expect(body, `${source} #${e.anchor} has text: remove its unwritten entry from EXEMPT_RUNS`).toEqual([]);
    }
  });

  it('limits a run to two 900px viewports, measured 1440px wide', () => {
    expect(RUN_VIEWPORT).toEqual({ width: 1440, height: 900 });
    expect(RUN_LIMIT_VH * RUN_VIEWPORT.height).toBe(1800);
  });
});

describe('the report', () => {
  const run = (top: number, height: number, exempt = 0, labels: string[] = []) => ({ top, bottom: top + height, height, exempt, net: height - exempt, labels });

  it('fails an enforced page only on a net run over the limit, reports the rest, and flags a missing page anchor', () => {
    const missing = EXEMPT_RUNS.find((e) => e.page === '/start/overview/' && e.anchor === 'license')!;
    const pages = new Map([
      ['/capabilities/x/', { wide: { template: 'capability', width: 1440, runs: [run(0, 2000), run(2000, 500)], small: [{ top: 300, bottom: 340 }], missing: [] } }],
      ['/start/overview/', { wide: { template: 'prose', width: 1440, runs: [run(0, 3000, 1500, ['#quick-start (b)'])], missing: [missing] } }],
      ['/background/grounded-agency/', { wide: { template: 'prose', width: 1440, runs: [run(0, 5000)], missing: [] } }],
    ]);
    const s = summarise(pages, { complete: false });
    expect(s.results.map((r) => [r.url, r.over.length, r.failing.length])).toEqual([
      ['/capabilities/x/', 1, 1],
      ['/start/overview/', 1, 0],
      ['/background/grounded-agency/', 1, 0],
    ]);
    expect(s.missing).toEqual(['/start/overview/#license']);
    const lines = reportLines(s);
    expect(lines[0]).toMatch(/^report \/background\/grounded-agency\/ \[prose\] run of 5000px/);
    expect(lines.find((l) => l.includes('/capabilities/x/'))).toMatch(/^FAIL .*; 1 figure\(s\) inside drawn under 96x64px, not counted;/);
    expect(lines.find((l) => l.includes('/start/overview/'))).toMatch(/^exempt .*1500px exempt \(#quick-start \(b\)\), net 1500px/);
    expect(lines.at(-1)).toBe('STALE  exempt run /start/overview/#license: no such heading');
  });

  it('keeps a margin of five body lines, 150px, under the limit', () => {
    // 17px text at line height 1.65 is 28.05px a line: 150px is about five lines.
    expect(RUN_MARGIN_PX).toBe(150);
    expect(summarise(new Map()).near).toBe(1650);
  });

  it('lists the enforced runs inside the margin, longest first, as warnings that do not fail', () => {
    const at = (top: number, net: number, from: string | null, to: string | null) => ({ ...run(top, net), from, to });
    const pages = new Map([
      ['/capabilities/x/', { wide: { template: 'capability', width: 1440, runs: [at(0, 1650, null, 'a'), at(2000, 1651, 'b', 'c'), at(4000, 1800, 'd', 'd')], missing: [] } }],
      ['/start/overview/', { wide: { template: 'prose', width: 1440, runs: [at(0, 1700, null, null), at(2000, 1801, 'e', 'f')], missing: [] } }],
      ['/background/grounded-agency/', { wide: { template: 'prose', width: 1440, runs: [at(0, 1790, 'g', 'h')], missing: [] } }],
    ]);
    const s = summarise(pages, { complete: false });
    // 1650px is at the margin's edge, not inside it; 1801px is over the limit
    // (a failure, not a warning); the report-only page has no NEAR lines.
    expect(s.results.map((r) => [r.url, r.near.map((x: { net: number }) => x.net), r.failing.length])).toEqual([
      ['/capabilities/x/', [1651, 1800], 0],
      ['/start/overview/', [1700], 1],
      ['/background/grounded-agency/', [], 0],
    ]);
    const near = nearLines(s);
    expect(near).toEqual([
      'NEAR   /capabilities/x/ [capability] run of 1800px net under #d, from y=4000px: 0px under the 1800px limit, inside the 150px margin',
      'NEAR   /start/overview/ [prose] run of 1700px net under the page top, from y=0px: 100px under the 1800px limit, inside the 150px margin',
      'NEAR   /capabilities/x/ [capability] run of 1651px net from #b to #c, from y=2000px: 149px under the 1800px limit, inside the 150px margin',
    ]);
    // reportLines prints them after the runs over the limit.
    const lines = reportLines(s);
    expect(lines.slice(-3)).toEqual(near);
    expect(lines.filter((l) => l.startsWith('FAIL'))).toHaveLength(1);
    expect(nearAnnotation(near[2]!)).toBe(
      '::warning title=Figure gap inside the margin::/capabilities/x/ [capability] run of 1651px net from #b to #c, from y=2000px: 149px under the 1800px limit, inside the 150px margin',
    );
    expect(nearAnnotation('NEAR   50% done\nnext')).toBe('::warning title=Figure gap inside the margin::50%25 done%0Anext');
  });

  it('calls a template entry stale when no page of its template has the heading', () => {
    const pages = new Map([['/domains/a/', { wide: { template: 'domain', width: 1440, runs: [], missing: EXEMPT_RUNS.filter((e) => e.page === 'template:domain') } }]]);
    expect(summarise(pages).missing).toEqual(['template:domain#customization-guide', 'template:domain#integration-examples']);
  });
});

describe('the sweep covers every page it names', () => {
  it('reads the current Standard from the /spec/ redirect the build writes', () => {
    expect(standardUrlFrom('/spec /spec/2.0.0/ 302\n/spec/ /spec/2.0.0/ 302\n')).toBe('/spec/2.0.0/');
    expect(() => standardUrlFrom('/old /new 301\n')).toThrow(/does not send \/spec\//);
  });

  it('names every enforced URL and exempt-run page that is not among the pages measured', () => {
    const run = { template: 'prose', width: 1440, runs: [], missing: [] };
    // Every enforced URL and exempt-run page of visual spec 3.12 and 4.2 but
    // /workflows/patterns/ and /community/citation/, with the Standard at 9.9.9.
    const urls = ['/spec/9.9.9/', '/start/overview/', '/guides/claude-agent-sdk/', '/capabilities/rollback/', '/compliance/eu-ai-act/', '/rfcs/0001/', '/developers/'];
    const pages = new Map(urls.map((u) => [u, { wide: run }]));
    expect(summarise(pages, { standardUrl: '/spec/9.9.9/' }).unmatched).toEqual([
      'enforced page /workflows/patterns/',
      'exempt run page /community/citation/',
      'exempt run page /workflows/patterns/',
    ]);
    // Without the Standard's URL its entries match no page.
    expect(summarise(pages).unmatched).toEqual([
      `enforced page ${CURRENT_STANDARD} (unresolved)`,
      'enforced page /workflows/patterns/',
      `exempt run page ${CURRENT_STANDARD} (unresolved)`,
      'exempt run page /community/citation/',
      'exempt run page /workflows/patterns/',
    ]);
    expect(reportLines(summarise(pages, { standardUrl: '/spec/9.9.9/' })).at(-1)).toBe('STALE  exempt run page /workflows/patterns/: not among the pages measured');
    // A sweep of chosen pages (--paths) cannot say what is missing.
    expect(summarise(pages, { complete: false, standardUrl: '/spec/9.9.9/' }).unmatched).toEqual([]);
  });

  it('throws when it measured no page, or fewer than it was given, listing the failures', () => {
    const r = (url: string) => ({ url }) as never;
    expect(() => assertMeasured(['/a/', '/b/'], [], [])).toThrow('check-runs: measured no page');
    expect(() => assertMeasured(['/a/', '/b/'], [r('/a/')], ['/b/ at 1440px: no .doc-main__body to measure'])).toThrow(
      'check-runs: measured 1 of 2 pages:\n  /b/ at 1440px: no .doc-main__body to measure',
    );
    expect(() => assertMeasured(['/a/', '/b/'], [r('/a/'), r('/b/')], [])).not.toThrow();
  });
});
