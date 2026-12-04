// Security round 12 (#142): the defects the round confirmed in the binding,
// each with the case that failed before its fix and a control.
import type { ThreadState } from '@standardagents/spec';
import { afterEach, describe, expect, it } from 'vitest';
import { z } from 'zod';
import { decideApproval, readApproval, requestApproval } from '../src/acs/approval.js';
import { groundedTool } from '../src/acs/grounded.js';
import { resetLayer } from '../src/acs/layer.js';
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
