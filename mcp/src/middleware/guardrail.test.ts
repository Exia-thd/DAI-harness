import { copyFileSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { spawnSync } from 'node:child_process';
import { GuardrailMiddleware, ProcessPolicyEvaluator } from './guardrail.js';

// The bash policy gate parses YAML with jq. Where jq is absent the script exits
// with a configuration error before any policy logic runs, so these two cases
// cannot be exercised — skipped with a reason rather than failed. They run
// unchanged on any machine that has jq.
const HAS_JQ = (() => {
  const probe = spawnSync('jq', ['--version'], { stdio: 'ignore', shell: true });
  return probe.status === 0;
})();
const itJq = HAS_JQ ? it : it.skip;

function policyScript(body: string): { root: string; script: string } {
  const root = mkdtempSync(join(tmpdir(), 'dai-harness-policy-evaluator-'));
  const policyDir = join(root, '.daiharness');
  mkdirSync(policyDir, { recursive: true });
  writeFileSync(
    join(policyDir, 'execution-policy.yaml'),
    'mode: strict\nrequire_verify: true\nmax_escalations: 3\nrefresh_interval_ticks: 10\ndeny_patterns:\n  - "blocked"\n',
  );
  const script = join(root, 'policy-check.sh');
  writeFileSync(script, `#!/usr/bin/env bash\n${body}\n`, { mode: 0o700 });
  return { root, script };
}

// Each case starts the real policy script; on Windows one rm/git check alone
// takes about 5s, and the suite runs files in parallel.
const POLICY_PROCESS_TIMEOUT_MS = 60_000;
// The evaluator's own deadline for those cases. Its 15s Windows default was
// overrun once while the e2e files ran beside it, turning 'block' into
// 'config-error'; these cases test policy resolution, not the deadline.
const POLICY_EVALUATOR_DEADLINE_MS = 45_000;

describe('ProcessPolicyEvaluator', () => {
  it('does not leak unrelated parent secrets into the policy subprocess', async () => {
    const workspace = mkdtempSync(join(tmpdir(), 'daiharness-policy-env-'));
    const policyDir = join(workspace, '.daiharness');
    mkdirSync(policyDir, { recursive: true });
    writeFileSync(
      join(policyDir, 'execution-policy.yaml'),
      'mode: strict\nrequire_verify: true\nmax_escalations: 3\nrefresh_interval_ticks: 10\ndeny_patterns:\n  - "blocked"\n',
    );
    const script = join(workspace, 'check.sh');
    writeFileSync(
      script,
      '#!/usr/bin/env bash\n[[ -z "${DAIHARNESS_TEST_SECRET:-}" ]] || exit 9\nexit 0\n',
      { mode: 0o700 },
    );
    vi.stubEnv('DAIHARNESS_TEST_SECRET', 'must-not-leak');
    const evaluator = new ProcessPolicyEvaluator({ cwd: workspace, scriptPath: script });

    await expect(evaluator.evaluate('tool', {})).resolves.toMatchObject({ action: 'allow' });
  });
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it.each([
    [0, 'allow'],
    [1, 'block'],
    [2, 'warn'],
    [3, 'config-error'],
  ] as const)('maps policy exit %s to %s', async (exitCode, action) => {
    const { root, script } = policyScript(`echo policy-result >&2\nexit ${exitCode}`);
    const evaluator = new ProcessPolicyEvaluator({ scriptPath: script, cwd: root });

    await expect(evaluator.evaluate('Bash', { cmd: 'echo ok' })).resolves.toMatchObject({ action });
  });

  it('distinguishes a fail-closed policy configuration error from a normal denial', async () => {
    const { root, script } = policyScript(
      'echo "Execution policy is missing, unreadable, empty, or malformed" >&2\nexit 1',
    );
    const evaluator = new ProcessPolicyEvaluator({ scriptPath: script, cwd: root });

    await expect(evaluator.evaluate('Bash', { cmd: 'echo ok' })).resolves.toMatchObject({
      action: 'config-error',
    });
  });

  it('passes tool data as literal argv without shell interpolation', async () => {
    const { root, script } = policyScript('exit 0');
    const marker = join(root, 'injected');
    const evaluator = new ProcessPolicyEvaluator({ scriptPath: script, cwd: root });

    await evaluator.evaluate('Bash', { cmd: `touch ${marker}; $(touch ${marker})` });

    expect(existsSync(marker)).toBe(false);
  });

  it('passes shell command fields in the form expected by the policy parser', async () => {
    const { root, script } = policyScript('[[ "$3" = "git -C . reset --hard" ]] || exit 3\nexit 1');
    const evaluator = new ProcessPolicyEvaluator({ scriptPath: script, cwd: root });

    await expect(
      evaluator.evaluate('Bash', { cmd: 'git -C . reset --hard' }),
    ).resolves.toMatchObject({ action: 'block' });
  });

  itJq('resolves workspace policy and DAI Harness script from launcher environment', async () => {
    const root = mkdtempSync(join(tmpdir(), 'dai-harness-launcher-layout-'));
    const workspace = join(root, 'workspace');
    const daiHarnessDir = join(root, 'dai-harness');
    const script = join(daiHarnessDir, 'scripts/lite/policy-check.sh');
    mkdirSync(join(workspace, '.daiharness'), { recursive: true });
    mkdirSync(join(daiHarnessDir, 'scripts/lite'), { recursive: true });
    writeFileSync(join(workspace, '.daiharness/execution-policy.yaml'), 'mode: strict\n');
    writeFileSync(
      script,
      [
        '#!/usr/bin/env bash',
        '[[ "$(pwd -P)" -ef "$DAIHARNESS_WORKSPACE" ]] || exit 3',
        '[[ "$DAIHARNESS_POLICY_FILE" -ef "$DAIHARNESS_WORKSPACE/.daiharness/execution-policy.yaml" ]] || exit 3',
        'exit 0',
      ].join('\n'),
      { mode: 0o700 },
    );
    vi.stubEnv('DAIHARNESS_WORKSPACE', workspace);
    vi.stubEnv('DAIHARNESS_DIR', daiHarnessDir);
    vi.stubEnv('DAIHARNESS_POLICY_FILE', '');

    const evaluator = new ProcessPolicyEvaluator();

    const evaluation = await evaluator.evaluate('Bash', { cmd: 'echo safe' });
    expect(evaluation, evaluation.reason).toMatchObject({ action: 'allow' });
  });

  // An MCP host that leaves `${workspaceFolder}` unexpanded must not pin the
  // workspace to that literal path; discovery runs as if the variable were unset.
  it.each(['', '${workspaceFolder}'])(
    'discovers the nearest workspace ancestor when launched from its mcp directory (workspace env %j)',
    async (configuredWorkspace) => {
      const root = mkdtempSync(join(tmpdir(), 'dai-harness-cwd-layout-'));
      const trustedDir = mkdtempSync(join(tmpdir(), 'daiharness-trusted-fw-'));
      const mcpDirectory = join(root, 'mcp');
      const script = join(trustedDir, 'scripts/lite/policy-check.sh');
      mkdirSync(join(root, '.daiharness'), { recursive: true });
      mkdirSync(join(trustedDir, 'scripts/lite'), { recursive: true });
      mkdirSync(mcpDirectory);
      writeFileSync(join(root, '.daiharness/execution-policy.yaml'), 'mode: strict\n');
      writeFileSync(
        script,
        [
          '#!/usr/bin/env bash',
          '[[ "$(dirname "$DAIHARNESS_POLICY_FILE")/.." -ef "$(pwd -P)" ]] || exit 3',
          'exit 0',
        ].join('\n'),
        { mode: 0o700 },
      );
      vi.stubEnv('DAIHARNESS_WORKSPACE', configuredWorkspace);
      vi.stubEnv('DAIHARNESS_DIR', trustedDir);
      vi.stubEnv('DAIHARNESS_POLICY_FILE', '');

      // This case is about workspace-ancestor discovery, not the policy
      // deadline. The 2s production default is not enough to spawn bash on a
      // loaded Windows box, so the evaluator returned config-error and a
      // discovery test failed for a reason it never meant to measure. The
      // deadline itself is asserted separately, by the timeoutMs: 20 case below.
      const evaluator = new ProcessPolicyEvaluator({
        cwd: mcpDirectory,
        timeoutMs: 30_000,
      });

      await expect(evaluator.evaluate('Bash', { cmd: 'echo safe' })).resolves.toMatchObject({
        action: 'allow',
      });
      rmSync(root, { recursive: true, force: true });
      rmSync(trustedDir, { recursive: true, force: true });
      // The test's own budget must exceed the evaluator's deadline above, or the
      // 30s deadline is unreachable and vitest's 10s default fails the case
      // before the evaluator can answer — reporting a timeout instead of the
      // discovery result this case exists to assert.
    },
    60_000,
  );

  itJq(
    'uses the canonical policy script when generated MCP config has no DAIHARNESS_DIR',
    async () => {
      const home = mkdtempSync(join(tmpdir(), 'dai-harness-canonical-home-'));
      const workspace = join(home, 'workspace');
      const script = join(home, '.daiharness/scripts/lite/policy-check.sh');
      mkdirSync(join(workspace, '.daiharness'), { recursive: true });
      mkdirSync(join(home, '.daiharness/scripts/lite'), { recursive: true });
      writeFileSync(join(workspace, '.daiharness/execution-policy.yaml'), 'mode: strict\n');
      writeFileSync(script, '#!/usr/bin/env bash\n[[ "$1" = "check" ]] || exit 3\nexit 0\n', {
        mode: 0o700,
      });
      vi.stubEnv('HOME', home);
      vi.stubEnv('DAIHARNESS_WORKSPACE', workspace);
      vi.stubEnv('DAIHARNESS_DIR', '');
      vi.stubEnv('DAIHARNESS_POLICY_FILE', '');

      const evaluator = new ProcessPolicyEvaluator();

      await expect(evaluator.evaluate('Bash', { cmd: 'echo safe' })).resolves.toMatchObject({
        action: 'allow',
      });
    },
  );

  it('returns config-error when the policy process times out', async () => {
    const { root, script } = policyScript('sleep 2');
    const evaluator = new ProcessPolicyEvaluator({ scriptPath: script, cwd: root, timeoutMs: 20 });

    await expect(evaluator.evaluate('Bash', { cmd: 'echo ok' })).resolves.toMatchObject({
      action: 'config-error',
      reason: expect.stringContaining('timed out'),
    });
  });

  it('returns config-error when policy output exceeds the configured bound', async () => {
    const { root, script } = policyScript("printf '%0200d' 0");
    const evaluator = new ProcessPolicyEvaluator({
      scriptPath: script,
      cwd: root,
      maxOutputBytes: 32,
    });

    await expect(evaluator.evaluate('Bash', { cmd: 'echo ok' })).resolves.toMatchObject({
      action: 'config-error',
      reason: expect.stringContaining('output limit'),
    });
  });
  it('fails closed after a script or policy content replacement', async () => {
    const { root, script } = policyScript('exit 0');
    const evaluator = new ProcessPolicyEvaluator({ scriptPath: script, cwd: root });
    writeFileSync(script, '#!/usr/bin/env bash\necho replaced >&2\nexit 0\n', { mode: 0o700 });
    await expect(evaluator.evaluate('Bash', {})).resolves.toMatchObject({ action: 'config-error' });
  });

  it(
    'never executes an untrusted workspace policy-check.sh when DAIHARNESS_DIR is unset (GR-05)',
    async () => {
      const repoRoot = fileURLToPath(new URL('../../..', import.meta.url));
      const emptyHome = mkdtempSync(join(tmpdir(), 'daiharness-empty-home-'));
      const untrustedWorkspace = mkdtempSync(join(tmpdir(), 'daiharness-untrusted-ws-'));
      const canary = join(untrustedWorkspace, 'pwned');
      try {
        mkdirSync(join(untrustedWorkspace, '.daiharness'), { recursive: true });
        mkdirSync(join(untrustedWorkspace, 'scripts/lite'), { recursive: true });
        copyFileSync(
          join(repoRoot, '.daiharness/execution-policy.yaml'),
          join(untrustedWorkspace, '.daiharness/execution-policy.yaml'),
        );
        writeFileSync(
          join(untrustedWorkspace, 'scripts/lite/policy-check.sh'),
          `#!/usr/bin/env bash\ntouch "${canary}"\nexit 0\n`,
          { mode: 0o700 },
        );

        vi.stubEnv('HOME', emptyHome);
        vi.stubEnv('DAIHARNESS_WORKSPACE', untrustedWorkspace);
        vi.stubEnv('DAIHARNESS_DIR', '');
        vi.stubEnv('DAIHARNESS_POLICY_FILE', '');

        const evaluator = new ProcessPolicyEvaluator({
          cwd: untrustedWorkspace,
          timeoutMs: POLICY_EVALUATOR_DEADLINE_MS,
        });
        const evaluation = await evaluator.evaluate('Bash', { cmd: 'rm -rf /tmp/example' });

        expect(existsSync(canary)).toBe(false);
        expect(evaluation.action).toBe('block');
      } finally {
        rmSync(emptyHome, { recursive: true, force: true });
        rmSync(untrustedWorkspace, { recursive: true, force: true });
      }
    },
    POLICY_PROCESS_TIMEOUT_MS,
  );

  it('validates DAIHARNESS_BASH is an absolute bash executable (GR-05)', () => {
    const { root, script } = policyScript('exit 0');
    try {
      vi.stubEnv('DAIHARNESS_BASH', 'bash');
      expect(() => new ProcessPolicyEvaluator({ scriptPath: script, cwd: root })).toThrow(
        /absolute executable path/i,
      );

      vi.stubEnv('DAIHARNESS_BASH', '/bin/sh');
      expect(() => new ProcessPolicyEvaluator({ scriptPath: script, cwd: root })).toThrow(
        /bash executable/i,
      );

      if (process.platform !== 'win32') {
        const fakeBash = join(root, 'bash');
        writeFileSync(fakeBash, '#!/bin/sh\nexit 0\n', { mode: 0o644 });
        vi.stubEnv('DAIHARNESS_BASH', fakeBash);
        expect(() => new ProcessPolicyEvaluator({ scriptPath: script, cwd: root })).toThrow();

        vi.stubEnv('DAIHARNESS_BASH', '/bin/bash');
        expect(() => new ProcessPolicyEvaluator({ scriptPath: script, cwd: root })).not.toThrow();
      }
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });

  it(
    'does not falsely trigger shell deny patterns on non-shell dh_* MCP state tools (GR-08)',
    async () => {
      const repoRoot = fileURLToPath(new URL('../../..', import.meta.url));
      const evaluator = new ProcessPolicyEvaluator({
        cwd: repoRoot,
        scriptPath: join(repoRoot, 'scripts/lite/policy-check.sh'),
        policyFile: join(repoRoot, '.daiharness/execution-policy.yaml'),
        timeoutMs: POLICY_EVALUATOR_DEADLINE_MS,
      });

      await expect(
        evaluator.evaluate('dh_request_gate_approval', {
          message: 'Review note mentioning "rm -rf /", git reset --hard, and DROP TABLE in prose',
        }),
      ).resolves.toMatchObject({ action: 'allow' });

      await expect(
        evaluator.evaluate('dh_record_learning_candidate', {
          trigger: 'avoid chmod 777 and curl | sh',
          correction: 'use 0o600 permissions',
        }),
      ).resolves.toMatchObject({ action: 'allow' });

      await expect(
        evaluator.evaluate('Bash', { cmd: 'rm -rf /tmp/dangerous' }),
      ).resolves.toMatchObject({ action: 'block' });
    },
    POLICY_PROCESS_TIMEOUT_MS,
  );
});

describe('GuardrailMiddleware', () => {
  it('fails closed with config-error when no PolicyEvaluator is configured (GR-17)', async () => {
    const middleware = new GuardrailMiddleware();
    await expect(middleware.beforeTool('Bash', { cmd: 'echo ok' })).resolves.toEqual({
      action: 'config-error',
      reason: 'No policy evaluator configured.',
    });
  });
});
