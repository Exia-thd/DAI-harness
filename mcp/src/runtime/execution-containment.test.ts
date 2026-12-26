import { mkdtempSync, mkdirSync, writeFileSync, renameSync, chmodSync, symlinkSync } from 'node:fs';
import { tmpdir, homedir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  ExecutionContainment,
  loadRuntimeTrustContext,
  loadRuntimeTrustContextIfPolicyPresent,
  loadRuntimeWorkspaceContext,
} from './execution-containment.js';
import { resolveRuntimeWorkspaceEnvironment } from '../index.js';

function fixture() {
  const root = mkdtempSync(join(tmpdir(), 'containment-'));
  mkdirSync(join(root, '.daiharness'));
  writeFileSync(join(root, '.daiharness', 'execution-policy.yaml'), 'mode: strict\n');
  return root;
}
const proposal = () => ({
  projectId: 'project-one',
  taskId: 'task-one',
  planDigest: 'a'.repeat(64),
  sourceRevision: 'b'.repeat(40),
  treeFingerprint: 'TREE:' + 'c'.repeat(64),
  acceptanceCriteriaDigest: 'd'.repeat(64),
  sourceVerifierSha256s: ['e'.repeat(64)],
  trigger: 'Local verified task outcome',
  correction: 'Keep the validated precondition',
});

describe('ExecutionContainment', () => {
  it('defers only absent policy after validating workspace and caller', () => {
    const root = mkdtempSync(join(tmpdir(), 'pending-containment-'));
    expect(loadRuntimeTrustContextIfPolicyPresent({ DAIHARNESS_WORKSPACE: root })).toBeNull();
    for (const workspace of ['/', homedir()]) {
      expect(() =>
        loadRuntimeTrustContextIfPolicyPresent({ DAIHARNESS_WORKSPACE: workspace }),
      ).toThrow('RUNTIME_WORKSPACE_BROAD_ROOT');
    }
    for (const environment of [
      { DAIHARNESS_WORKSPACE: root, DAIHARNESS_RUNTIME_MODE: 'production' },
      { DAIHARNESS_WORKSPACE: root, DAIHARNESS_RUNTIME_MODE: 'other' },
      {
        DAIHARNESS_WORKSPACE: root,
        DAIHARNESS_RUNTIME_MODE: 'production',
        DAIHARNESS_CALLER_ID: 'safe',
        DAIHARNESS_CONTAINMENT_PROFILE: 'other',
      },
    ])
      expect(() => loadRuntimeTrustContextIfPolicyPresent(environment)).toThrow(
        'RUNTIME_TRUST_CONTEXT_INVALID',
      );
  });

  it('does not defer an existing unsafe policy or a symlink', () => {
    const root = fixture();
    const path = join(root, '.daiharness', 'execution-policy.yaml');
    if (process.platform !== 'win32') {
      chmodSync(path, 0o666);
      expect(() => loadRuntimeTrustContextIfPolicyPresent({ DAIHARNESS_WORKSPACE: root })).toThrow(
        'EXECUTION_POLICY_INVALID',
      );
      chmodSync(path, 0o600);
      renameSync(path, path + '.original');
      symlinkSync(path + '.original', path);
      expect(() => loadRuntimeTrustContextIfPolicyPresent({ DAIHARNESS_WORKSPACE: root })).toThrow(
        'EXECUTION_POLICY_INVALID',
      );
    }
  });

  it('admits only the bounded learning-proposal shape without expanding general authority', () => {
    const root = fixture();
    const containment = new ExecutionContainment(
      loadRuntimeTrustContext({ DAIHARNESS_WORKSPACE: root }),
    );
    expect(containment.admit('dh_record_learning_candidate', proposal()).allowed).toBe(true);
    for (const args of [
      {},
      { ...proposal(), command: 'arbitrary command' },
      { ...proposal(), path: '../outside' },
      { ...proposal(), sourceVerifierSha256s: [] },
      { ...proposal(), sourceVerifierSha256s: ['e'.repeat(64), 'e'.repeat(64)] },
      { ...proposal(), trigger: 'x'.repeat(1025) },
      { ...proposal(), projectId: '../escape' },
      { ...proposal(), treeFingerprint: 'unverified' },
      { ...proposal(), scope: false },
    ])
      expect(containment.admit('dh_record_learning_candidate', args).code).toBe(
        'CONTAINMENT_INVALID_ARGUMENTS',
      );
    for (const name of [
      'dh_record_learning_candidate_typo',
      'constructor',
      '__proto__',
      'toString',
      'Bash',
      'WebFetch',
    ]) {
      expect(containment.admit(name, proposal()).code).toBe('CONTAINMENT_UNKNOWN_TOOL');
    }
  });

  it('allows registered state tools and denies unknown and filesystem effects', () => {
    const root = fixture();
    const containment = new ExecutionContainment(
      loadRuntimeTrustContext({ DAIHARNESS_WORKSPACE: root }),
    );
    expect(containment.admit('dh_get_current_phase', {}).allowed).toBe(true);
    for (const toolName of [
      'dh_get_product_intent',
      'dh_initialize_product_intent',
      'dh_apply_product_delta',
      'dh_get_product_goal_projection',
      'dh_evaluate_product_clarification',
    ]) {
      expect(containment.admit(toolName, {}).allowed).toBe(true);
    }
    expect(containment.admit('dh_get_product_intent_typo', {}).code).toBe(
      'CONTAINMENT_UNKNOWN_TOOL',
    );
    expect(containment.admit('unknown', {}).code).toBe('CONTAINMENT_UNKNOWN_TOOL');
    expect(containment.admit('Bash', {}).code).toBe('CONTAINMENT_UNKNOWN_TOOL');
    expect(containment.admit('WebFetch', {}).code).toBe('CONTAINMENT_UNKNOWN_TOOL');
    expect(containment.admit('dh_load_skill_overlay', { name: 'software-engineer' }).allowed).toBe(
      true,
    );
    expect(containment.admit('dh_load_skill_overlay', { name: '../escape' }).code).toBe(
      'CONTAINMENT_INVALID_ARGUMENTS',
    );
  });
  it('admits only bounded local pipeline verification, never production replay', () => {
    const root = fixture();
    const local = loadRuntimeTrustContext({ DAIHARNESS_WORKSPACE: root });
    const gate = new ExecutionContainment(local);
    expect(gate.admit('dh_advance_to_next_phase', { turn: 'turn-1' }).allowed).toBe(true);
    expect(gate.admit('dh_advance_to_next_phase', { command: 'run' }).allowed).toBe(false);
    expect(gate.admit('dh_advance_to_next_phase', { turn: '../escape' }).allowed).toBe(false);
    expect(
      new ExecutionContainment({ ...local, mode: 'production' }).admit(
        'dh_advance_to_next_phase',
        {},
      ).code,
    ).toBe('CONTAINMENT_EFFECT_DENIED');
  });
  it('fails closed after policy replacement and validates production identity/profile', () => {
    const root = fixture();
    const containment = new ExecutionContainment(
      loadRuntimeTrustContext({ DAIHARNESS_WORKSPACE: root }),
    );
    writeFileSync(join(root, '.daiharness', 'replacement'), 'mode: audit\n');
    renameSync(
      join(root, '.daiharness', 'replacement'),
      join(root, '.daiharness', 'execution-policy.yaml'),
    );
    expect(containment.admit('dh_get_current_phase', {}).code).toBe('CONTAINMENT_POLICY_CHANGED');
    expect(() =>
      loadRuntimeTrustContext({
        DAIHARNESS_WORKSPACE: root,
        DAIHARNESS_RUNTIME_MODE: 'production',
      }),
    ).toThrow('RUNTIME_TRUST_CONTEXT_INVALID');
    expect(() =>
      loadRuntimeTrustContext({
        DAIHARNESS_WORKSPACE: root,
        DAIHARNESS_RUNTIME_MODE: 'staging',
      }),
    ).toThrow('RUNTIME_TRUST_CONTEXT_INVALID');
  });

  it('falls back to resolved workspace when DAIHARNESS_WORKSPACE is unset or unresolved template', () => {
    const root = fixture();
    expect(
      loadRuntimeWorkspaceContext(
        resolveRuntimeWorkspaceEnvironment({ DAIHARNESS_WORKSPACE: '${workspaceFolder}' }, root),
      ).workspace,
    ).toBe(loadRuntimeWorkspaceContext({ DAIHARNESS_WORKSPACE: root }).workspace);
    expect(
      loadRuntimeWorkspaceContext(resolveRuntimeWorkspaceEnvironment({}, root)).workspace,
    ).toBe(loadRuntimeWorkspaceContext({ DAIHARNESS_WORKSPACE: root }).workspace);
    expect(() =>
      loadRuntimeWorkspaceContext(
        resolveRuntimeWorkspaceEnvironment({ DAIHARNESS_WORKSPACE: homedir() }, root),
      ),
    ).toThrow('RUNTIME_WORKSPACE_BROAD_ROOT');
  });
});
