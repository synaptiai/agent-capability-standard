/**
 * Manual overrides of the authority trust model (STANDARD v1.2.0 §8.4, as
 * RFC-0013 amends it): an override replaces, by a person's or an agent's
 * decision, a trust score or which value won a conflict. The trust model's
 * `overrides` says whether overrides are allowed, whether they cite anchors
 * and whether a person must make them; every override names its actor and
 * is recorded before it takes effect.
 *
 * `grounded_agency/trust.py` (`manual_override`) is the Python
 * implementation, and both are held to `tests/conformance/trust/override.json`.
 */
import type { Json } from './canonical.js';
import { redactAnchor, redactJson } from './redact.js';

/** The members of the trust model's `overrides`; any other, except `x-...`, makes the model invalid. */
export const OVERRIDE_MEMBERS = ['allow_manual_override', 'requires_anchors', 'requires_person', 'audit_required'] as const;

/** Why an override is refused, in the order an implementation checks them: the first that applies is the reason. */
export const OVERRIDE_REASONS = ['invalid_model', 'overrides_off', 'no_actor', 'person_required', 'no_anchor'] as const;

export type OverrideReason = (typeof OVERRIDE_REASONS)[number];

/** The kinds of party an agent identity names (section 5.17). */
export const ACTOR_KINDS = ['agent', 'human', 'service'] as const;

/** The trust model's `overrides`, checked by {@link checkOverrides}. */
export interface OverrideRules {
  allow_manual_override?: boolean;
  requires_anchors?: boolean;
  requires_person?: boolean;
  audit_required?: boolean;
}

/** An override the trust model's `overrides` do not allow, or a model whose `overrides` is invalid. */
export class OverrideRefused extends Error {
  readonly reason: OverrideReason;

  constructor(reason: OverrideReason, message: string) {
    super(message);
    this.name = 'OverrideRefused';
    this.reason = reason;
  }
}

function isObject(value: unknown): value is { [key: string]: unknown } {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/**
 * The trust model's `overrides`, checked. Absent (`undefined` or `null`) is
 * an empty block: overrides allowed, anchors required, no person required.
 * Throws {@link OverrideRefused} with reason `invalid_model` when it is not
 * an object, has a member other than {@link OVERRIDE_MEMBERS} and `x-...`
 * ones, gives one of those a value that is not a boolean, or sets
 * `requires_anchors` or `audit_required` to false: every override cites
 * evidence and is recorded, so a model that says otherwise is refused.
 */
export function checkOverrides(overrides: unknown): OverrideRules {
  if (overrides === undefined || overrides === null) return {};
  if (!isObject(overrides)) {
    throw new OverrideRefused('invalid_model', "the trust model's overrides must be an object (section 8.4)");
  }
  const rules: OverrideRules = {};
  for (const [name, value] of Object.entries(overrides)) {
    if (name.startsWith('x-')) continue;
    if (!(OVERRIDE_MEMBERS as readonly string[]).includes(name)) {
      throw new OverrideRefused('invalid_model', `the trust model's overrides has an unknown member ${JSON.stringify(name)} (section 8.4)`);
    }
    if (typeof value !== 'boolean') {
      throw new OverrideRefused('invalid_model', `overrides.${name} must be true or false (section 8.4)`);
    }
    rules[name as keyof OverrideRules] = value;
  }
  if (rules.requires_anchors === false) {
    throw new OverrideRefused(
      'invalid_model',
      'overrides.requires_anchors cannot be false: every override cites at least one evidence anchor for the value it sets (section 8.4)',
    );
  }
  if (rules.audit_required === false) {
    throw new OverrideRefused(
      'invalid_model',
      'overrides.audit_required cannot be false: every override is recorded before it takes effect (section 8.4)',
    );
  }
  return rules;
}

/** An agent identity of section 5.17: a non-empty `principal` and a `kind` of {@link ACTOR_KINDS}. */
function validActor(actor: unknown): actor is { [key: string]: Json } & { principal: string; kind: string } {
  return (
    isObject(actor) &&
    typeof actor['principal'] === 'string' &&
    actor['principal'] !== '' &&
    (ACTOR_KINDS as readonly unknown[]).includes(actor['kind'])
  );
}

/** A manual override: what it targets, the value it had and the value it sets, who made it and what it cites. */
export interface ManualOverride {
  target: string;
  previous: Json;
  value: Json;
  /** The actor's agent identity (section 5.17); refused when absent. */
  actorIdentity?: Json | undefined;
  anchors: readonly Json[];
  /** Writes the action record; the override takes effect only once it returns. */
  record(record: { [key: string]: Json }): void | Promise<void>;
  /** The record's timestamp; the current time when absent. */
  now?: string;
  /** Registered secrets, redacted beside the default patterns (section 6.7). */
  secrets?: readonly string[];
}

/**
 * A manual override (section 8.4) under the trust model's `overrides`.
 *
 * It is refused ({@link OverrideRefused}), with the first reason that
 * applies: the `overrides` is invalid (`invalid_model`,
 * {@link checkOverrides}); `allow_manual_override` is false
 * (`overrides_off`); there is no valid actor identity (`no_actor`);
 * `requires_person` is true and the actor's `kind` is not `human`
 * (`person_required`); no anchor is cited (`no_anchor`).
 *
 * Otherwise its action record, redacted as section 6.7 says (each anchor
 * as {@link redactAnchor} keeps it), is passed to `record` and awaited
 * before this resolves; if `record` throws, the override does not take
 * effect. Apply the value only after this resolves. Resolves to the record.
 */
export async function manualOverride(overrides: unknown, override: ManualOverride): Promise<{ [key: string]: Json }> {
  const rules = checkOverrides(overrides);
  if (rules.allow_manual_override === false) {
    throw new OverrideRefused('overrides_off', 'the trust model allows no manual override (section 8.4)');
  }
  const actor = override.actorIdentity;
  if (!validActor(actor)) {
    throw new OverrideRefused(
      'no_actor',
      'a manual override names who made it: an agent identity with a principal and a kind of agent, human or service (section 8.4)',
    );
  }
  if (rules.requires_person === true && actor.kind !== 'human') {
    throw new OverrideRefused('person_required', 'the trust model requires a person for a manual override (section 8.4)');
  }
  if (override.anchors.length === 0) {
    throw new OverrideRefused('no_anchor', 'a manual override cites at least one evidence anchor for the value it sets (section 8.4)');
  }
  const secrets = override.secrets ?? [];
  const body: { [key: string]: Json } = {
    action_id: crypto.randomUUID().replace(/-/g, ''),
    timestamp: override.now ?? new Date().toISOString(),
    actor: actor.kind,
    actor_identity: { ...actor },
    intent: `manual trust override of ${override.target}`,
    status: 'executed',
    details: { target: override.target, previous: override.previous, value: override.value },
  };
  const redacted = redactJson(body, secrets).value as { [key: string]: Json };
  const record: { [key: string]: Json } = {
    ...redacted,
    anchors: override.anchors.map((anchor) => redactAnchor(anchor, secrets).value),
  };
  await override.record(record);
  return record;
}
