// Figures of the domains index (visual spec 3.6) placed in the README's own
// sections: under each "Choosing a Domain" H3, what that profile sets; and
// under "How Domains Demonstrate Domain-Agnostic Capabilities", the domain
// parameter the capability that section names takes in each catalog's
// workflows. The page and its Markdown copy both call these functions.
import type { Heading, RootContent } from 'mdast';
import { loadOntology } from '../data/ontology';
import type { DomainProfile } from '../data/profiles';
import { loadWorkflows } from '../data/workflows';
import { headingText, parseMarkdown } from './anchors';
import { approvalLadder, checkpointPolicy, ladderCaption, policyWord, type Ladder } from './domain-figures';
import { currentStandardText } from './spec-figures';
import { fieldRows } from './spec-tail-figures';
import { andList, plural } from './words';

const squash = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '');

/** The README section the per-profile figures go into (its GitHub id). */
export const CHOOSING_ANCHOR = 'choosing-a-domain';
/** The README section the domain-parameter figure goes under (its GitHub id). */
export const AGNOSTIC_ANCHOR = 'how-domains-demonstrate-domain-agnostic-capabilities';
/** The README sections whose heading a profile-effect figure follows. */
export const CUSTOM_ANCHOR = 'creating-a-custom-domain';
export const STATUS_ANCHOR = 'status-of-domain-profiles';

/** What a member §5.21.2 does not mark informative does once a host applies the profile (Standard 1.2.0 §5.21.3, §4.4.2, §5.20, §8.3, §11.6). */
const ENFORCED_EFFECTS: Readonly<Record<string, string>> = {
  trust_weights: 'Replaces source weights where a host computes trust scores',
  risk_thresholds: 'Raises the flags of steps and calls: more need approval, or a person',
  checkpoint_policy: 'Raises requires_checkpoint for the capabilities it names',
  evidence_policy: 'A grounding policy: an ungrounded output fails, F505; one below minimum_confidence fails, F504',
  allowed_destinations: 'A destination policy: a send it does not allow fails, F504, before approval',
};
const IDENTIFYING_EFFECTS: Readonly<Record<string, string>> = {
  domain: 'Names the profile; no effect on a run',
  version: "The profile's own version; no effect on a run",
  standard: 'Checked when the profile loads: a Standard the implementation does not support fails, V109',
  ontology: "Checked when the profile loads: an ontology whose major differs from the implementation's fails, V109",
};
const INFORMATIVE = 'Informative; no effect';

export type MemberKind = 'enforced' | 'identifies' | 'informative';
export interface MemberEffect {
  member: string;
  effect: string;
  kind: MemberKind;
}

/**
 * Every member of a profile, in the order of the Standard's §5.21.2 field
 * table, with what it does once a host applies the profile. A member the
 * table marks "Informative; no effect" is informative; every other member
 * must have its effect above, and the build fails when §5.21.2 names one
 * that has none or when an effect above names a member §5.21.2 does not
 * define. Drawn under "Creating a Custom Domain", whose steps set these
 * members.
 */
export function memberEffects(std: { source: string; text: string } = currentStandardText()): MemberEffect[] {
  const where = `${std.source} §5.21.2`;
  const rows = fieldRows(std.text, '5.21.2 ', std.source);
  const out = rows.map((r): MemberEffect => {
    const member = r.name.replace(/`/g, '');
    if (r.description === INFORMATIVE) return { member, effect: 'None: informative', kind: 'informative' };
    const enforced = ENFORCED_EFFECTS[member];
    if (enforced) return { member, effect: enforced, kind: 'enforced' };
    const identifies = IDENTIFYING_EFFECTS[member];
    if (identifies) return { member, effect: identifies, kind: 'identifies' };
    throw new Error(`${where}: member ${member} is not informative, and the profile members figure gives it no effect`);
  });
  for (const m of [...Object.keys(ENFORCED_EFFECTS), ...Object.keys(IDENTIFYING_EFFECTS)]) {
    if (!out.some((r) => r.member === m && r.kind !== 'informative')) throw new Error(`${where}: the profile members figure gives an effect to ${m}, which the table does not define or marks informative`);
  }
  return out;
}

export const MEMBERS_TITLE = 'What each member does once a profile is applied';
export function membersCaption(members: readonly MemberEffect[] = memberEffects()): string {
  const count = (k: MemberKind) => members.filter((m) => m.kind === k).length;
  return (
    `${count('enforced')} of a profile's ${members.length} members change what a run or a call may do, and only ever tighten it (trust weights replace weights either way); ` +
    `${count('identifies')} identify the profile and the versions it is written for, and the other ${count('informative')} are informative.`
  );
}

/** Where a profile is applied, and where it is not (the README's "Status of Domain Profiles", Standard 1.2.0 §5.21.1). */
export const APPLIERS: readonly { who: string; how: string; applies: boolean }[] = [
  { who: 'The reference executor', how: 'Run.start(profiles=...), WorkflowRunner(profiles=...)', applies: true },
  { who: 'The validator', how: 'tools/validate_workflows.py --profile', applies: true },
  { who: 'The Python adapter', how: 'GroundedAgentConfig(profiles=...)', applies: true },
  { who: 'The Standard Agents binding and TypeScript hosts', how: 'Through the WebAssembly core', applies: true },
  { who: "A workflow's profile field", how: 'Records the profile it was written for; applies nothing', applies: false },
  { who: 'The plugin hooks', how: 'Read no profile', applies: false },
];
export const APPLIERS_TITLE = 'Who applies a domain profile';
export function appliersCaption(): string {
  return `${APPLIERS.filter((a) => a.applies).length} hosts and tools apply the profiles they are given; a workflow's own profile field and the plugin hooks apply none.`;
}

/** The profile key an H3 title names ("Multi-modal" -> multimodal), or null. */
export function headingProfileKey(title: string, keys: readonly string[]): string | null {
  return keys.find((k) => squash(k) === squash(title)) ?? null;
}

export interface Glance {
  key: string;
  ladder: Ladder | null;
  triggers: number;
  /** "4 always, 1 high risk", or null with no checkpoint rules. */
  triggerLevels: string | null;
  defined: number;
  proposed: number;
}

export function glance(d: DomainProfile): Glance {
  const policy = checkpointPolicy(d.profile);
  return {
    key: d.key,
    ladder: approvalLadder(d.profile),
    triggers: policy?.triggers.length ?? 0,
    triggerLevels: policy && policy.triggers.length > 0 ? andList(policy.levels.map((l) => `${l.count} ${policyWord(l.level)}`)) : null,
    defined: d.workflows.filter((w) => w.defined).length,
    proposed: d.workflows.filter((w) => !w.defined).length,
  };
}

export function glanceTitle(g: Glance): string {
  return `What the ${g.key} profile sets`;
}

export function glanceCaption(g: Glance): string {
  const ladder = g.ladder ? ladderCaption(g.ladder) : 'The profile sets no risk thresholds.';
  return `${ladder} It names ${plural(g.triggers, 'checkpoint rule')} and ${plural(g.defined + g.proposed, 'workflow')}.`;
}

export interface ParameterRow {
  /** A domain key, or null for the reference catalog. */
  domain: string | null;
  values: { value: string; workflows: string[] }[];
}

export interface ParameterAcross {
  capability: string;
  title: string;
  caption: string;
  rows: ParameterRow[];
}

/** The first backticked ontology id in a section's paragraphs, in source order. */
function namedCapability(blocks: RootContent[]): string | null {
  const known = new Set(loadOntology().capabilities.map((c) => c.id));
  for (const b of blocks) {
    if (b.type !== 'paragraph') continue;
    for (const c of b.children) if (c.type === 'inlineCode' && known.has(c.value)) return c.value;
  }
  return null;
}

/**
 * The domain parameter values the capability named in the README's
 * "How Domains Demonstrate ..." section takes in each catalog's steps,
 * reference catalog first, then the domain catalogs. Null when the README
 * has no such section or it names no capability.
 */
export function parameterAcross(readmeText: string): ParameterAcross | null {
  const nodes = parseMarkdown(readmeText).children;
  const i = nodes.findIndex((n) => n.type === 'heading' && n.depth === 2 && headingText(n).startsWith('How Domains Demonstrate'));
  if (i === -1) return null;
  const end = nodes.findIndex((n, j) => j > i && n.type === 'heading' && (n as Heading).depth <= 2);
  const cap = namedCapability(nodes.slice(i + 1, end === -1 ? undefined : end));
  if (!cap) return null;
  const { core, domain } = loadWorkflows();
  const catalogs: { domain: string | null; wfs: typeof core }[] = [
    { domain: null, wfs: core },
    ...[...new Set(domain.map((w) => w.domain!))].map((k) => ({ domain: k, wfs: domain.filter((w) => w.domain === k) })),
  ];
  const rows = catalogs
    .map((c) => {
      const m = new Map<string, string[]>();
      for (const w of c.wfs) {
        for (const s of w.steps) {
          if (s.capability !== cap || !s.domain) continue;
          const list = m.get(s.domain) ?? [];
          if (!list.includes(w.id)) list.push(w.id);
          m.set(s.domain, list);
        }
      }
      return { domain: c.domain, values: [...m].map(([value, workflows]) => ({ value, workflows })) };
    })
    .filter((r) => r.values.length > 0);
  const all = new Set(rows.flatMap((r) => r.values.map((v) => v.value)));
  const shared = [...all].filter((v) => rows.filter((r) => r.values.some((x) => x.value === v)).length > 1);
  const caption =
    `Across ${plural(rows.length, 'catalog')}, ${cap} steps take ${plural(all.size, 'domain value')}` +
    (shared.length === 0 ? ', and no value appears in more than one catalog.' : `; only ${andList(shared)} ${shared.length === 1 ? 'appears' : 'appear'} in more than one catalog.`);
  return { capability: cap, title: `The domain parameter of ${cap} in each catalog's workflows`, caption, rows };
}
