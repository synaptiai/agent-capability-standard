// Security round 12 (#142): the defects the round confirmed in the binding,
// each with the case that failed before its fix and a control.
import type { ThreadState } from '@standardagents/spec';
import { afterEach, describe, expect, it } from 'vitest';
import { z } from 'zod';
import type { ProfileFlags, ProfilePolicy } from '@synaptiai/acs-core/wasm';
import { decideApproval, readApproval, requestApproval } from '../src/acs/approval.js';
import { groundedTool } from '../src/acs/grounded.js';
import { configureLayer, resetLayer } from '../src/acs/layer.js';
import { lintAgentBindings } from '../src/acs/lint.js';
import { effectiveFlags, type CapabilityId } from '../src/acs/ontology.js';
import { bindingProfiles } from '../src/acs/profiles.js';
import { actionRecord, readTrace } from '../src/acs/records.js';
import { memoryThread, user } from './memory_thread.js';

afterEach(() => resetLayer());

describe('a rejection racing the use of an approval keeps the approval the call used (#1)', () => {
  // alice approves; while her rejection is being recorded, the call uses her
  // approval and runs. The rejection is refused (closed, 409 at the
  // endpoint), as a late rejection by another approver is. Before, it had
  // already cleared alice's approval: the used round listed only a
  // rejection, under the decision_id the call's record cites as approved.
  const deploy = (ran: { n: number }) =>
    groundedTool({
      name: 'deploy',
      capability: 'execute',
      description: 'Deploy.',
      approval: { min_approvers: 1, expires_ms: 600_000 },
      args: z.object({ v: z.string() }),
      execute: async () => {
        ran.n++;
        return { result: 'ok', success: true, evidence_anchors: [] };
      },
    });

  for (const rejecter of ['alice', 'bob']) {
    it(`${rejecter} rejects while the call uses alice's approval`, async () => {
      const ran = { n: 0 };
      const tool = deploy(ran);
      const t = memoryThread();
      const asked = await tool.execute(t.state, { v: '1' });
      expect(asked.error_code).toBe('F502');
      const digest = asked.error_data?.['digest'] as string;
      await decideApproval(t.state, user('alice'), digest, 'approved', Date.now());
      // The endpoint's store runs the call to completion just before it
      // writes the rejection.
      const endpoint = t.endpointState();
      let fired = false;
      const racing = new Proxy(endpoint as object, {
        get(target, prop, receiver) {
          if (prop === 'setValue') {
            return async (key: string, value: unknown) => {
              if (!fired && key.includes('rejected')) {
                fired = true;
                expect((await tool.execute(t.state, { v: '1' })).status).toBe('success');
              }
              return endpoint.setValue(key, value);
            };
          }
          return Reflect.get(target, prop, receiver);
        },
      }) as unknown as ThreadState;
      await expect(decideApproval(racing, user(rejecter), digest, 'rejected', Date.now())).rejects.toThrow(
        /took up this request/,
      );
      expect(fired).toBe(true);
      expect(ran.n).toBe(1);
      const record = (await readApproval(t.state, digest))!;
      expect(record.used_at).toBeDefined();
      const decisions = record.decisions.map((d) => [d.approver, d.decision]);
      expect(decisions).toContainEqual(['alice', 'approved']);
      const executed = (await readTrace(t.state)).find((e) => e.action === 'deploy' && e.status === 'executed')!;
      const cited = actionRecord(executed, 'thread-1').approval as { decision: string; decision_id: string };
      expect(cited.decision).toBe('approved');
      // Each decision_id names one decision: the one the call's record cites
      // is the approval.
      const ids = record.decisions.map((d) => d.decision_id);
      expect(new Set(ids).size).toBe(ids.length);
      expect(record.decisions.find((d) => d.decision_id === cited.decision_id)?.decision).toBe('approved');
      // The round, closed by the next request, keeps the approval.
      await requestApproval(t.state, record.shown, { min_approvers: 1, expires_ms: 600_000 }, Date.now());
      const closed = (await readApproval(t.state, digest))!.history!.at(-1)!;
      expect(closed.decisions.map((d) => [d.approver, d.decision])).toContainEqual(['alice', 'approved']);
    });
  }

  it('a rejection before the call replaces the approval, under its own decision_id', async () => {
    const ran = { n: 0 };
    const tool = deploy(ran);
    const t = memoryThread();
    const digest = (await tool.execute(t.state, { v: '1' })).error_data?.['digest'] as string;
    const approved = await decideApproval(t.state, user('alice'), digest, 'approved', Date.now());
    const after = await decideApproval(t.state, user('alice'), digest, 'rejected', Date.now());
    expect(after.decisions.map((d) => [d.approver, d.decision])).toEqual([['alice', 'rejected']]);
    expect(after.decisions[0]!.decision_id).not.toBe(approved.decisions[0]!.decision_id);
    expect((await tool.execute(t.state, { v: '1' })).status).toBe('error');
    expect(ran.n).toBe(0);
  });
});

describe('a nested call starts only while the composite that covers it runs (#4)', () => {
  // outer, approved by alice after a checkpoint, invokes its listed tool and
  // does not wait for it. The nested call takes its token while outer runs;
  // its started entry is held until outer's code has settled, so its own
  // code would start after outer's call failed. Before, it ran covered by
  // outer's approval and checkpoint; a nested composite covered its own
  // nested calls with that authority for its whole run.
  const args = z.object({}).passthrough();
  const save = () =>
    groundedTool({
      name: 'save',
      capability: 'checkpoint',
      description: 'save',
      args,
      execute: async (_s, _a, call) => ({ checkpoint_id: `cp-${call.seq}`, evidence_anchors: [] }),
    });
  const write = (ran: string[]) =>
    groundedTool({
      name: 'write',
      capability: 'mutate',
      description: 'write',
      args,
      execute: async (_s, a) => {
        ran.push(`write ${String(a['path'])}`);
        return { success: true, evidence_anchors: [] };
      },
    });

  /** Hold the first started entry of `tool` until `release` is called. */
  const holdStarted = (t: ReturnType<typeof memoryThread>, tool: string) => {
    let release!: () => void;
    const released = new Promise<void>((r) => (release = r));
    let reached!: () => void;
    const held = new Promise<void>((r) => (reached = r));
    const setValue = t.state.setValue.bind(t.state);
    let once = false;
    (t.state as { setValue: typeof setValue }).setValue = async (key: string, value: unknown) => {
      const entry = value as { action?: unknown; status?: unknown } | null;
      if (!once && entry !== null && typeof entry === 'object' && entry.action === tool && entry.status === 'started') {
        once = true;
        reached();
        await released;
      }
      return setValue(key, value);
    };
    return { held, release };
  };

  const approve = async (t: ReturnType<typeof memoryThread>, name: string) => {
    const request = await requestApproval(t.state, [{ action: name, capability: 'invoke', args: {} }], {}, Date.now());
    await decideApproval(t.state, user('alice'), request.digest, 'approved', Date.now());
  };

  it('a nested call whose code would start after the composite failed is refused (F504)', async () => {
    const t = memoryThread();
    const ran: string[] = [];
    const w = write(ran);
    const gate = holdStarted(t, 'write');
    let nested: Promise<unknown> | undefined;
    const outer = groundedTool({
      name: 'outer',
      capability: 'invoke',
      invokes: { write: w } as never,
      description: 'outer',
      args,
      execute: async (state) => {
        nested = state.invokeTool('write', { path: 'a' });
        await gate.held;
        setTimeout(gate.release, 0);
        throw new Error('outer gave up');
      },
    });
    for (const [name, tool] of Object.entries({ save: save(), write: w, outer })) t.tools.set(name, tool as never);
    await (t.tools.get('save') as { execute: (s: ThreadState, a: object) => Promise<unknown> }).execute(t.state, {});
    await approve(t, 'outer');
    const result = await outer.execute(t.state, {});
    expect(result.status).toBe('error');
    const inner = (await nested) as { status: string; error_code?: string };
    expect(inner.error_code).toBe('F504');
    expect(ran).toEqual([]);
    const entry = (await readTrace(t.state)).find((e) => e.action === 'write')!;
    expect(entry.status).toBe('refused');
  });

  it('a nested composite covers no call once the composite that covered it has ended', async () => {
    const t = memoryThread();
    const ran: string[] = [];
    const w = write(ran);
    let innerStarted!: () => void;
    const innerRuns = new Promise<void>((r) => (innerStarted = r));
    let outerSettled!: () => void;
    const outerDone = new Promise<void>((r) => (outerSettled = r));
    const inner = groundedTool({
      name: 'inner',
      capability: 'invoke',
      invokes: { write: w } as never,
      description: 'inner',
      args,
      execute: async (state) => {
        innerStarted();
        await outerDone;
        await new Promise((r) => setTimeout(r, 0));
        const r = (await state.invokeTool('write', { path: 'x' })) as { status: string; error_code?: string };
        return { result: r.error_code ?? r.status, evidence_anchors: [] };
      },
    });
    let nested: Promise<unknown> | undefined;
    const outer = groundedTool({
      name: 'outer',
      capability: 'invoke',
      invokes: { inner } as never,
      description: 'outer',
      args,
      execute: async (state) => {
        nested = state.invokeTool('inner', {});
        await innerRuns;
        throw new Error('outer gave up');
      },
    });
    for (const [name, tool] of Object.entries({ save: save(), write: w, inner, outer })) t.tools.set(name, tool as never);
    await (t.tools.get('save') as { execute: (s: ThreadState, a: object) => Promise<unknown> }).execute(t.state, {});
    await approve(t, 'outer');
    expect((await outer.execute(t.state, {})).status).toBe('error');
    outerSettled();
    const done = (await nested) as { status: string; result?: unknown };
    expect(done.status).toBe('success');
    expect(JSON.parse(String(done.result)).result).toBe('F504');
    expect(ran).toEqual([]);
  });

  it('the control: a nested call the composite waits for runs covered', async () => {
    const t = memoryThread();
    const ran: string[] = [];
    const w = write(ran);
    const outer = groundedTool({
      name: 'outer',
      capability: 'invoke',
      invokes: { write: w } as never,
      description: 'outer',
      args,
      execute: async (state) => {
        const r = (await state.invokeTool('write', { path: 'a' })) as { status: string };
        return { result: r.status, evidence_anchors: [] };
      },
    });
    for (const [name, tool] of Object.entries({ save: save(), write: w, outer })) t.tools.set(name, tool as never);
    await (t.tools.get('save') as { execute: (s: ThreadState, a: object) => Promise<unknown> }).execute(t.state, {});
    await approve(t, 'outer');
    expect((await outer.execute(t.state, {})).status).toBe('success');
    expect(ran).toEqual(['write a']);
    const entry = (await readTrace(t.state)).find((e) => e.action === 'write')!;
    expect(entry.status).toBe('executed');
    expect(entry.covered_by).toBeDefined();
  });
});

describe('the lint reports F506 for a stop tool the layer\'s later profiles refuse (#7)', () => {
  // A grounded tool defined before configureLayer changes the layer's
  // profiles refuses every call (R407). The lint read the flags it computed
  // when it was defined, and reported nothing for a stop tool tied to it.
  const profiles = (flags: (c: CapabilityId) => Partial<ProfileFlags>) =>
    bindingProfiles(
      {
        checkProfiles: () => ({ diagnostics: [], suggestions: [] }),
        profileFlags: (_p: unknown[], c: CapabilityId): ProfileFlags =>
          ({ ...effectiveFlags(c).flags, person: false, ...flags(c) }) as ProfileFlags,
        profilePolicy: (): ProfilePolicy => ({ minimum_confidence: null, grounding: [], destinations: [], trust_weights: {} }),
      } as never,
      [{ domain: 'core' }] as never,
    );
  const agent = { name: 'a', sideA: { prompt: 'p', stopTool: 'finish' }, sideB: { human: true } } as never;
  const finish = () =>
    groundedTool({
      name: 'finish',
      capability: 'retrieve',
      description: 'finish',
      args: z.object({}).passthrough(),
      execute: async () => ({ data: 1, evidence_anchors: [] }) as never,
    });
  const refused = async (tool: ReturnType<typeof finish>) =>
    ((await tool.execute(memoryThread().state, {})) as { error_code?: string }).error_code;

  it('profiles that raise approval, configured after the tool was defined', async () => {
    const tool = finish();
    configureLayer({ profiles: profiles(() => ({ requires_approval: true, person: true })) });
    expect(lintAgentBindings(agent, { finish: tool }).map((d) => d.code)).toEqual(['F506']);
    expect(await refused(tool)).toBe('R407');
  });

  it('profiles removed after the tool was defined', async () => {
    configureLayer({ profiles: profiles(() => ({})) });
    const tool = finish();
    configureLayer({});
    expect(lintAgentBindings(agent, { finish: tool }).map((d) => d.code)).toEqual(['F506']);
    expect(await refused(tool)).toBe('R407');
  });

  it('the controls: the tool defined after configureLayer', async () => {
    configureLayer({ profiles: profiles(() => ({ requires_approval: true, person: true })) });
    expect(lintAgentBindings(agent, { finish: finish() }).map((d) => d.code)).toEqual(['F506']);
    resetLayer();
    configureLayer({ profiles: profiles(() => ({})) });
    expect(lintAgentBindings(agent, { finish: finish() })).toEqual([]);
  });
});
