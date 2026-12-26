import { spawn } from 'node:child_process';
import {
  accessSync,
  constants,
  existsSync,
  lstatSync,
  readFileSync,
  realpathSync,
  statSync,
} from 'node:fs';
import { createHash } from 'node:crypto';
import { homedir } from 'node:os';
import { basename, delimiter, dirname, isAbsolute, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export type PolicyAction = 'allow' | 'warn' | 'block' | 'config-error';

export interface PolicyEvaluation {
  action: PolicyAction;
  reason?: string;
}

export interface PolicyEvaluator {
  evaluate(toolName: string, arguments_: Record<string, unknown>): Promise<PolicyEvaluation>;
}

export interface ProcessPolicyEvaluatorOptions {
  cwd?: string;
  scriptPath?: string;
  policyFile?: string;
  timeoutMs?: number;
  maxOutputBytes?: number;
}

// Windows pays for every process the policy script starts (MSYS bash, then
// Python for the builtin rm/git/chmod rules). One `rm -rf` check measured 5.2s
// on a working Windows host, so a 5s deadline turned every git or rm command
// into a config-error and blocked it. A timeout still fails closed.
const DEFAULT_TIMEOUT_MS = process.platform === 'win32' ? 15_000 : 2_000;
const DEFAULT_MAX_OUTPUT_BYTES = 64 * 1024;
const ANSI_COLOR_PATTERN = new RegExp(`${String.fromCharCode(27)}\\[[0-9;]*m`, 'g');

function cleanOutput(output: string): string {
  return output.replace(ANSI_COLOR_PATTERN, '').trim();
}

function isConfigurationError(output: string): boolean {
  return /execution policy is missing, unreadable, empty, or malformed|policy configuration error/i.test(
    output,
  );
}

const NON_SHELL_MCP_STATE_TOOL = /^dh_[a-z0-9_]+$/;

function serializePolicyArguments(toolName: string, arguments_: Record<string, unknown>): string {
  if (typeof arguments_.cmd === 'string') return arguments_.cmd;
  if (typeof arguments_.command === 'string') return arguments_.command;
  if (NON_SHELL_MCP_STATE_TOOL.test(toolName)) return '';
  return JSON.stringify(arguments_);
}

function findWorkspaceRoot(startDirectory: string): string {
  let directory = resolve(startDirectory);
  let policyFile = resolve(directory, '.daiharness/execution-policy.yaml');
  while (!existsSync(policyFile)) {
    const parent = dirname(directory);
    if (parent === directory) return resolve(startDirectory);
    directory = parent;
    policyFile = resolve(directory, '.daiharness/execution-policy.yaml');
  }
  return directory;
}

function validateBashExecutable(candidate: string): string {
  if (!isAbsolute(candidate)) {
    throw new Error('DAIHARNESS_BASH must be an absolute executable path');
  }
  const name = basename(candidate).toLowerCase();
  const allowedName = process.platform === 'win32' ? name === 'bash.exe' : name === 'bash';
  if (!allowedName) {
    throw new Error('DAIHARNESS_BASH must reference a bash executable');
  }
  const resolved = realpathSync(candidate);
  const info = statSync(resolved);
  if (!info.isFile()) {
    throw new Error('DAIHARNESS_BASH is not a regular file');
  }
  if (process.platform !== 'win32') {
    if ((info.mode & 0o022) !== 0) {
      throw new Error('DAIHARNESS_BASH is writable by group or others');
    }
    accessSync(resolved, constants.X_OK);
  }
  return resolved;
}

function resolveBashExecutable(): string {
  const configured = process.env.DAIHARNESS_BASH?.trim();
  if (configured) return validateBashExecutable(configured);
  if (process.platform !== 'win32') return '/bin/bash';

  const candidates: string[] = [];
  for (const envName of ['ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)']) {
    const base = process.env[envName]?.trim();
    if (base) {
      candidates.push(join(base, 'Git', 'bin', 'bash.exe'));
      candidates.push(join(base, 'Git', 'usr', 'bin', 'bash.exe'));
    }
  }
  const localAppData = process.env.LOCALAPPDATA?.trim();
  if (localAppData) {
    candidates.push(join(localAppData, 'Programs', 'Git', 'bin', 'bash.exe'));
    candidates.push(join(localAppData, 'Programs', 'Git', 'usr', 'bin', 'bash.exe'));
  }
  for (const entry of (process.env.PATH ?? '').split(delimiter)) {
    const directory = entry.replace(/^"|"$/g, '').trim();
    if (directory) candidates.push(join(directory, 'bash.exe'));
  }
  return candidates.find((candidate) => existsSync(candidate)) ?? 'bash.exe';
}

function defaultScriptPath(): string {
  const configuredRoot = process.env.DAIHARNESS_DIR?.trim();
  if (configuredRoot) {
    const configuredScript = resolve(configuredRoot, 'scripts/lite/policy-check.sh');
    if (existsSync(configuredScript)) return configuredScript;
  }
  const packagedScript = fileURLToPath(
    new URL('../../runtime-support/scripts/lite/policy-check.sh', import.meta.url),
  );
  if (existsSync(packagedScript)) return packagedScript;
  const canonicalScript = resolve(
    process.env.HOME || homedir(),
    '.daiharness/scripts/lite/policy-check.sh',
  );
  if (existsSync(canonicalScript)) return canonicalScript;
  const frameworkCheckoutScript = fileURLToPath(
    new URL('../../../scripts/lite/policy-check.sh', import.meta.url),
  );
  if (existsSync(frameworkCheckoutScript)) return frameworkCheckoutScript;
  throw new Error('Trusted execution policy script not found');
}

function shellPath(value: string): string {
  if (process.platform !== 'win32') return value;
  const normalized = value.replace(/\\/g, '/');
  const drive = /^([A-Za-z]):\/(.*)$/.exec(normalized);
  return drive ? `/${drive[1].toLowerCase()}/${drive[2]}` : normalized;
}

const WINDOWS_SYSTEM_ENVIRONMENT = [
  'SYSTEMROOT',
  'SystemRoot',
  'WINDIR',
  'TEMP',
  'TMP',
  'PATHEXT',
  'COMSPEC',
  'USERPROFILE',
  'APPDATA',
  'LOCALAPPDATA',
  'PROGRAMDATA',
] as const;

function safePolicyEnvironment(cwd: string, policyFile: string): NodeJS.ProcessEnv {
  const environment: NodeJS.ProcessEnv = {
    PATH: process.env.PATH,
    HOME: process.env.HOME,
    LANG: process.env.LANG,
    LC_ALL: process.env.LC_ALL,
    TMPDIR: process.env.TMPDIR,
    DAIHARNESS_WORKSPACE: shellPath(cwd),
    DAIHARNESS_POLICY_FILE: shellPath(policyFile),
  };
  if (process.env.DAIHARNESS_TELEMETRY_DIR) {
    environment.DAIHARNESS_TELEMETRY_DIR = shellPath(process.env.DAIHARNESS_TELEMETRY_DIR);
  }
  if (process.platform === 'win32') {
    // Without these, Git Bash and the Python the policy script starts stall
    // past the evaluator deadline, and every call becomes a config-error.
    // None of them carries a credential.
    for (const name of WINDOWS_SYSTEM_ENVIRONMENT) {
      if (process.env[name] !== undefined) environment[name] = process.env[name];
    }
  }
  return Object.fromEntries(
    Object.entries(environment).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  );
}

function secureRegularFile(path: string, label: string): string {
  const info = lstatSync(path);
  if (!info.isFile() || info.isSymbolicLink()) throw new Error(`${label} is not a regular file`);
  if (process.platform !== 'win32' && (info.mode & 0o022) !== 0)
    throw new Error(`${label} is writable by group or others`);
  if (typeof process.getuid === 'function' && info.uid !== process.getuid()) {
    throw new Error(`${label} is not owned by the current user`);
  }
  return realpathSync(path);
}
function snapshot(path: string) {
  const info = lstatSync(path);
  return `${info.dev}:${info.ino}:${info.mode}:${info.uid}:${createHash('sha256').update(readFileSync(path)).digest('hex')}`;
}

export class ProcessPolicyEvaluator implements PolicyEvaluator {
  private readonly cwd: string;
  private readonly bashExecutable: string;
  private readonly scriptPath: string;
  private readonly policyFile: string;
  private readonly timeoutMs: number;
  private readonly maxOutputBytes: number;
  private readonly scriptSnapshot: string;
  private readonly policySnapshot: string;

  constructor(options: ProcessPolicyEvaluatorOptions = {}) {
    // A host that does not expand `${workspaceFolder}` passes the literal
    // through; treat it as unset rather than resolving a path that is not there.
    const configuredWorkspace = process.env.DAIHARNESS_WORKSPACE;
    this.cwd = realpathSync(
      configuredWorkspace && !/\$\{[^}]+\}/.test(configuredWorkspace)
        ? resolve(configuredWorkspace)
        : findWorkspaceRoot(options.cwd ?? process.cwd()),
    );
    this.bashExecutable = resolveBashExecutable();
    this.scriptPath = secureRegularFile(
      options.scriptPath ?? defaultScriptPath(),
      'Execution policy script',
    );
    this.policyFile = secureRegularFile(
      resolve(
        options.policyFile ??
          (process.env.DAIHARNESS_POLICY_FILE ||
            resolve(this.cwd, '.daiharness/execution-policy.yaml')),
      ),
      'Execution policy file',
    );
    this.timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    this.maxOutputBytes = options.maxOutputBytes ?? DEFAULT_MAX_OUTPUT_BYTES;
    this.scriptSnapshot = snapshot(this.scriptPath);
    this.policySnapshot = snapshot(this.policyFile);
  }

  evaluate(toolName: string, arguments_: Record<string, unknown>): Promise<PolicyEvaluation> {
    return new Promise((resolveEvaluation) => {
      try {
        if (
          snapshot(this.scriptPath) !== this.scriptSnapshot ||
          snapshot(this.policyFile) !== this.policySnapshot
        ) {
          resolveEvaluation({
            action: 'config-error',
            reason: 'Execution policy identity changed.',
          });
          return;
        }
      } catch {
        resolveEvaluation({
          action: 'config-error',
          reason: 'Execution policy cannot be revalidated.',
        });
        return;
      }
      const child = spawn(
        this.bashExecutable,
        [this.scriptPath, 'check', toolName, serializePolicyArguments(toolName, arguments_)],
        {
          cwd: this.cwd,
          env: safePolicyEnvironment(this.cwd, this.policyFile),
          shell: false,
          stdio: ['ignore', 'pipe', 'pipe'],
        },
      );
      let output = '';
      let outputBytes = 0;
      let settled = false;

      const finish = (evaluation: PolicyEvaluation) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolveEvaluation(evaluation);
      };
      const append = (chunk: Buffer) => {
        outputBytes += chunk.byteLength;
        if (outputBytes > this.maxOutputBytes) {
          child.kill('SIGKILL');
          finish({
            action: 'config-error',
            reason: `Execution policy output limit exceeded (${this.maxOutputBytes} bytes).`,
          });
          return;
        }
        output += chunk.toString('utf8');
      };
      const timer = setTimeout(() => {
        child.kill('SIGKILL');
        finish({
          action: 'config-error',
          reason: `Execution policy timed out after ${this.timeoutMs}ms.`,
        });
      }, this.timeoutMs);

      child.stdout.on('data', append);
      child.stderr.on('data', append);
      child.on('error', (error) => {
        finish({
          action: 'config-error',
          reason: `Execution policy failed to start: ${error.message}`,
        });
      });
      child.on('close', (code, signal) => {
        if (settled) return;
        const reason = cleanOutput(output);
        if (signal) {
          finish({
            action: 'config-error',
            reason: `Execution policy terminated by ${signal}${reason ? `: ${reason}` : '.'}`,
          });
          return;
        }
        if (
          isConfigurationError(reason) ||
          (code === 0 && /policy file .*not found.*bootstrap mode/i.test(reason))
        ) {
          finish({ action: 'config-error', reason: reason || 'Execution policy file is missing.' });
          return;
        }
        const action: PolicyAction =
          code === 0 ? 'allow' : code === 1 ? 'block' : code === 2 ? 'warn' : 'config-error';
        finish({
          action,
          reason:
            reason ||
            (action === 'config-error'
              ? `Execution policy exited with unsupported code ${String(code)}.`
              : undefined),
        });
      });
    });
  }
}

export class GuardrailMiddleware {
  constructor(private readonly evaluator?: PolicyEvaluator) {}

  async beforeTool(
    toolName: string,
    arguments_: Record<string, unknown>,
  ): Promise<PolicyEvaluation> {
    if (!this.evaluator) {
      return {
        action: 'config-error',
        reason: 'No policy evaluator configured.',
      };
    }
    try {
      return await this.evaluator.evaluate(toolName, arguments_);
    } catch (error) {
      return {
        action: 'config-error',
        reason: `Execution policy evaluator failed: ${error instanceof Error ? error.message : String(error)}`,
      };
    }
  }
}
