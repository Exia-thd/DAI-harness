import { execFile, spawn, type ChildProcessWithoutNullStreams } from 'node:child_process';
import { resolve } from 'node:path';
import { existsSync } from 'node:fs';
import { homedir } from 'node:os';
import { performance } from 'node:perf_hooks';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import type {
  PipelineTransitionGate,
  PipelineTransitionRequest,
} from '../../core/ports/PipelineTransitionGate.js';

/** Trusted framework runner; never executes a script selected from the client workspace. */
const packagedSupport = fileURLToPath(new URL('../../../runtime-support/', import.meta.url));

export class ProcessPipelineTransitionGate implements PipelineTransitionGate {
  constructor(
    private workspace: string,
    private framework: string,
    private timeoutMs = 320_000,
  ) {}

  private requestCleanup(child: ChildProcessWithoutNullStreams): void {
    if (!child.pid) return;
    if (process.platform === 'win32') {
      execFile(
        'taskkill',
        ['/F', '/T', '/PID', String(child.pid)],
        { windowsHide: true, timeout: 5000 },
        () => {
          // Best-effort process-tree termination; close/exit confirms termination.
        },
      );
    } else {
      process.kill(-child.pid, 'SIGKILL');
    }
  }

  private probeProcessGroup(pgid: number): void {
    process.kill(-pgid, 0);
  }

  private async waitForPosixGroupQuiescence(pgid: number, budgetMs = 500): Promise<void> {
    const deadline = performance.now() + budgetMs;
    let lastStatus = 'group still present';
    for (;;) {
      try {
        this.probeProcessGroup(pgid);
        lastStatus = 'group still present';
      } catch (error) {
        const code = (error as NodeJS.ErrnoException).code;
        if (code === 'ESRCH') return;
        lastStatus = code ?? (error instanceof Error ? error.message : String(error));
      }
      if (performance.now() >= deadline) {
        throw new Error(
          `Gate process cleanup failed: POSIX process group cleanup unconfirmed (${lastStatus})`,
        );
      }
      await delay(5);
    }
  }

  async check(request: PipelineTransitionRequest, signal?: AbortSignal): Promise<void> {
    if (signal?.aborted) throw new Error('Pipeline gate cancelled');
    const windows = process.platform === 'win32';
    const support = existsSync(packagedSupport) ? packagedSupport : this.framework;
    const script = resolve(support, 'scripts/lite/pipeline_transition_gate.py');
    // Credentials and gate overrides are never forwarded to the trusted gate script.
    const env: NodeJS.ProcessEnv = {};
    for (const key of [
      'PATH',
      'HOME',
      'USERPROFILE',
      'TMPDIR',
      'TMP',
      'TEMP',
      'LANG',
      'LC_ALL',
      'SYSTEMROOT',
      'COMSPEC',
      'PATHEXT',
    ]) {
      if (process.env[key]) env[key] = process.env[key];
    }
    const resolvedHome = homedir();
    if (resolvedHome) {
      env.HOME ??= resolvedHome;
      if (windows) env.USERPROFILE ??= resolvedHome;
    }

    const args = [
      '-I',
      '-B',
      '-X',
      'utf8',
      script,
      '--workspace',
      this.workspace,
      '--run-id',
      request.runId,
      '--phase',
      String(request.phase),
      '--kind',
      request.kind,
      '--started-at',
      request.startedAt,
    ];
    if (request.turn !== undefined) args.push('--turn', request.turn);

    const pythonBin = process.env.DAIHARNESS_PYTHON_BIN?.trim() || (windows ? 'python' : 'python3');

    await new Promise<void>((resolveCheck, rejectCheck) => {
      const child = spawn(pythonBin, args, {
        cwd: this.workspace,
        env,
        shell: false,
        detached: !windows,
        windowsHide: true,
        stdio: ['pipe', 'pipe', 'pipe'],
      });
      const ownedPgid = !windows && child.pid ? child.pid : undefined;
      let posixQuiescencePromise: Promise<void> | undefined;
      let failure: Error | undefined;
      let cleanupFailure: Error | undefined;
      let terminationRequested = false;
      let settled = false;

      const ensurePosixQuiescence = (): Promise<void> | undefined => {
        if (ownedPgid === undefined) return undefined;
        if (!posixQuiescencePromise) {
          posixQuiescencePromise = this.waitForPosixGroupQuiescence(ownedPgid);
          void posixQuiescencePromise.catch((error) => {
            const msg = error instanceof Error ? error.message : String(error);
            cleanupFailure = new Error(
              Array.from(new Set([cleanupFailure?.message, msg].filter(Boolean))).join('; '),
            );
            if (settled) return;
            settled = true;
            clearTimeout(timer);
            signal?.removeEventListener('abort', abort);
            child.stdin.destroy();
            child.stdout.destroy();
            child.stderr.destroy();
            rejectCheck(
              new Error(
                Array.from(
                  new Set([failure?.message, cleanupFailure?.message].filter(Boolean)),
                ).join('; '),
              ),
            );
          });
        }
        return posixQuiescencePromise;
      };

      const cleanup = () => {
        if (settled) return;
        if (child.pid && !terminationRequested) {
          try {
            this.requestCleanup(child);
            terminationRequested = true;
          } catch (error) {
            const code = (error as NodeJS.ErrnoException).code;
            if (code === 'ESRCH') terminationRequested = true;
            else cleanupFailure ??= new Error(`Gate process cleanup failed: ${code}`);
          }
        }
        if (!windows) ensurePosixQuiescence();
      };

      const abort = () => {
        failure = new Error('Pipeline gate cancelled; state unchanged');
        cleanup();
      };
      signal?.addEventListener('abort', abort, { once: true });
      if (signal?.aborted) abort();

      const timer = setTimeout(() => {
        failure = new Error('Pipeline gate timed out; state unchanged');
        cleanup();
      }, this.timeoutMs);

      let stdout = '';
      let stderr = '';
      let bytes = 0;
      const collect = (chunk: Buffer, channel: 'out' | 'err') => {
        bytes += chunk.byteLength;
        if (bytes > 128 * 1024) {
          failure = new Error('Pipeline gate output limit exceeded');
          cleanup();
          return;
        }
        if (channel === 'out') stdout += chunk.toString('utf8');
        else stderr += chunk.toString('utf8');
      };
      child.stdout.on('data', (chunk) => collect(chunk, 'out'));
      child.stderr.on('data', (chunk) => collect(chunk, 'err'));
      child.on('error', (error) => {
        failure = error;
        cleanup();
      });
      child.stdin.on('error', (error: NodeJS.ErrnoException) => {
        if (error.code !== 'EPIPE') cleanupFailure = error;
      });
      child.on('exit', () => {
        cleanup();
      });
      child.on('close', (code) => {
        clearTimeout(timer);
        signal?.removeEventListener('abort', abort);
        cleanup();
        if (settled) return;
        settled = true;
        void (async () => {
          if (ownedPgid !== undefined) {
            try {
              await ensurePosixQuiescence();
            } catch (error) {
              const msg = error instanceof Error ? error.message : String(error);
              cleanupFailure = new Error(
                Array.from(new Set([cleanupFailure?.message, msg].filter(Boolean))).join('; '),
              );
            }
          }
          if (failure || cleanupFailure) {
            rejectCheck(
              new Error(
                Array.from(
                  new Set([failure?.message, cleanupFailure?.message].filter(Boolean)),
                ).join('; '),
              ),
            );
            return;
          }
          try {
            const result = JSON.parse(stdout);
            if (
              code !== 0 ||
              result.allow !== true ||
              !Array.isArray(result.reasons) ||
              result.reasons.length
            ) {
              throw new Error(
                Array.isArray(result.reasons) && result.reasons.length
                  ? result.reasons.join('; ')
                  : stderr.slice(0, 500) || 'Invalid gate result',
              );
            }
            resolveCheck();
          } catch (error) {
            rejectCheck(
              new Error(
                `Pipeline prerequisites failed: ${error instanceof Error ? error.message : stderr.slice(0, 500)}`,
              ),
            );
          }
        })().catch(rejectCheck);
      });
    });

    if (signal?.aborted) throw new Error('Pipeline gate cancelled; state unchanged');
  }
}
