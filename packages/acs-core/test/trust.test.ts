import { describe, expect, it } from 'vitest';
import type { Json } from '../src/canonical.js';
import { checkOverrides, manualOverride, OVERRIDE_REASONS, OverrideRefused } from '../src/trust.js';
// The override vectors, read in place; the Python implementation
// (grounded_agency/trust.py) is held to the same file.
import vectors from '../../../tests/conformance/trust/override.json' with { type: 'json' };

interface Vector {
  name: string;
  overrides?: Json;
  override: { target: string; previous: Json; value: Json; actor_identity?: Json; anchors: Json[]; now: string };
  expect: { record?: { [key: string]: Json }; refused?: string };
}

const cases = vectors.vectors as Vector[];

function run(v: Vector, kept: Json[]): Promise<{ [key: string]: Json }> {
  return manualOverride(v.overrides, {
    target: v.override.target,
    previous: v.override.previous,
    value: v.override.value,
    actorIdentity: v.override.actor_identity,
    anchors: v.override.anchors,
    now: v.override.now,
    record: (r) => {
      kept.push(r);
    },
  });
}

describe('manual override vectors (STANDARD v1.2.0 §8.4)', () => {
  it('names every reason, in order, and has a vector for each', () => {
    expect(vectors.standard).toBe('1.2.0');
    expect(vectors.status).toBe('normative');
    expect(vectors.reasons).toEqual([...OVERRIDE_REASONS]);
    const refused = new Set(cases.map((v) => v.expect.refused));
    for (const reason of OVERRIDE_REASONS) expect(refused.has(reason), reason).toBe(true);
  });

  it.each(cases.map((v) => [v.name, v] as const))('%s', async (_name, v) => {
    const kept: Json[] = [];
    if (v.expect.refused !== undefined) {
      const error = await run(v, kept).then(
        () => undefined,
        (e: unknown) => e,
      );
      expect(error).toBeInstanceOf(OverrideRefused);
      expect((error as OverrideRefused).reason).toBe(v.expect.refused);
      expect(kept).toEqual([]);
      return;
    }
    const record = await run(v, kept);
    expect(kept).toEqual([record]);
    for (const [member, value] of Object.entries(v.expect.record ?? {})) {
      expect(record[member], member).toEqual(value);
    }
    expect(String(record['intent'])).toContain(v.override.target);
  });

  it('refuses an invalid overrides member when the model is checked', () => {
    for (const v of cases.filter((c) => c.expect.refused === 'invalid_model')) {
      expect(() => checkOverrides(v.overrides), v.name).toThrow(OverrideRefused);
    }
  });

  it('does not take effect when the record cannot be written', async () => {
    const error = await manualOverride(
      {},
      {
        target: 't',
        previous: 0,
        value: 1,
        actorIdentity: { principal: 'alice', kind: 'human' },
        anchors: [{ ref: 'file:review.md', kind: 'file' }],
        record: () => {
          throw new Error('store offline');
        },
      },
    ).then(
      () => undefined,
      (e: unknown) => e,
    );
    expect((error as Error).message).toBe('store offline');
  });
});
