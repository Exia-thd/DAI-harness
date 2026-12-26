import { execFile } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { constants as fsConstants } from 'node:fs';
import { chmod, lstat, mkdir, open, readdir, rename, rm, unlink } from 'node:fs/promises';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);
const LEASE_SCHEMA = 'dai-harness-mcp-lifecycle-lease/v1' as const;
const LEASE_ID_PATTERN = /^mcp-[a-f0-9]{32}$/;
const ADMISSION_LOCK_ID = 'mcp-admission';
const MAX_LEASE_BYTES = 16 * 1024;

function assertLeaseId(leaseId: string): string {
  if (typeof leaseId !== 'string' || !LEASE_ID_PATTERN.test(leaseId)) {
    throw new Error('invalid_lease_id');
  }
  return leaseId;
}

function assertLockId(leaseId: string): string {
  if (
    typeof leaseId !== 'string' ||
    (leaseId !== ADMISSION_LOCK_ID && !LEASE_ID_PATTERN.test(leaseId))
  ) {
    throw new Error('invalid_lease_id');
  }
  return leaseId;
}

function isPosixNoSuchProcessError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false;
  const candidate = error as {
    code?: unknown;
    killed?: unknown;
    signal?: unknown;
    stdout?: unknown;
    stderr?: unknown;
  };
  if (candidate.killed || candidate.signal) return false;
  if (candidate.code !== 1) return false;
  const stdout = typeof candidate.stdout === 'string' ? candidate.stdout.trim() : '';
  const stderr = typeof candidate.stderr === 'string' ? candidate.stderr.trim() : '';
  return stdout === '' && stderr === '';
}

export interface ProcessIdentity {
  pid: number;
  pidStartedAt: string;
  pgid: number;
  parentPid: number;
  parentStartedAt: string;
  commandDigest: string;
}

export interface ProcessInspector {
  inspect(pid: number): Promise<ProcessIdentity | null>;
}

export interface SignalSender {
  signal(pid: number, signal: NodeJS.Signals): Promise<void>;
}

export interface LifecycleLease {
  schema: typeof LEASE_SCHEMA;
  leaseId: string;
  ownerToken: string;
  version: number;
  workspaceId: string;
  sessionId: string;
  identity: ProcessIdentity;
  commandDigest: string;
  issuedAtMs: number;
  expiresAtMs: number;
  inFlight: number;
  status: 'open' | 'closed';
  handoff?: {
    fromSessionId: string;
    toSessionId: string;
    atMs: number;
  };
}

interface AcquireInput {
  workspaceId: string;
  sessionId: string;
  identity: ProcessIdentity;
  ttlMs: number;
  inFlight?: number;
}

interface StoreOptions {
  root?: string;
  inspector?: ProcessInspector;
  sender?: SignalSender;
  now?: () => number;
  wait?: (milliseconds: number) => Promise<void>;
  graceMs?: number;
}

export type ReapResult =
  | 'reaped'
  | 'unowned'
  | 'owner_mismatch'
  | 'identity_mismatch'
  | 'in_flight'
  | 'not_expired'
  | 'dead_reclaimed'
  | 'closed';
export type ReleaseResult =
  'released' | 'unowned' | 'owner_mismatch' | 'version_mismatch' | 'closed';

function digest(value: unknown): string {
  return createHash('sha256').update(JSON.stringify(value)).digest('hex');
}

function sameIdentity(left: ProcessIdentity, right: ProcessIdentity): boolean {
  return (
    left.pid === right.pid &&
    left.pidStartedAt === right.pidStartedAt &&
    left.pgid === right.pgid &&
    left.parentPid === right.parentPid &&
    left.parentStartedAt === right.parentStartedAt &&
    left.commandDigest === right.commandDigest
  );
}

function hasBoundCommandIdentity(lease: LifecycleLease): boolean {
  return (
    /^[0-9a-f]{64}$/.test(lease.commandDigest) &&
    lease.commandDigest === lease.identity.commandDigest
  );
}

async function psValue(pid: number, field: string): Promise<string> {
  const { stdout } = await execFileAsync('ps', ['-o', `${field}=`, '-p', String(pid)]);
  return stdout.trim();
}

interface RawProcessFacts {
  pidStartedAt: string;
  pgid: number;
  parentPid: number;
  command: string;
}

/** One process and its parent, from a single PowerShell launch.
 *
 * Starting PowerShell costs well over a second here, and lease reconciliation
 * inspects every stored lease at startup - so asking twice per process turned
 * a boot into tens of seconds. Ask once and return both.
 */
const WINDOWS_PROCESS_FACTS_TIMEOUT_MS = 60_000;

async function windowsProcessFacts(
  pid: number,
): Promise<{ current: RawProcessFacts; parentStartedAt: string } | null> {
  const script =
    `$ErrorActionPreference='Stop';` +
    `$p = Get-CimInstance Win32_Process -Filter "ProcessId=${pid}";` +
    `if (-not $p) { exit 1 };` +
    `$parent = $null;` +
    `if ($p.ParentProcessId -gt 0) { $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ParentProcessId)" -ErrorAction SilentlyContinue };` +
    `$parentStart = '';` +
    `if ($parent) { $parentStart = $parent.CreationDate.ToString('o') };` +
    `'{0}|{1}|{2}|{3}' -f $p.CreationDate.ToString('o'), $p.ParentProcessId, $parentStart, $p.CommandLine`;
  const { stdout } = await execFileAsync(
    'powershell',
    ['-NoProfile', '-NonInteractive', '-Command', script],
    {
      // A wedged WMI service blocks Get-CimInstance forever. The rejection
      // lands in the caller's catch, which keeps the lease as uncertain.
      timeout: WINDOWS_PROCESS_FACTS_TIMEOUT_MS,
    },
  );
  const [startedAt, parent, parentStartedAt, ...rest] = stdout.trim().split('|');
  const command = rest.join('|');
  const parentPid = Number.parseInt(parent, 10);
  if (!startedAt || !command || !Number.isSafeInteger(parentPid)) return null;
  // Windows has no process groups. `pgid` only ever participates in the
  // identity equality check here - it is never used to signal a group - so
  // binding it to the pid keeps the identity exact without inventing one.
  return {
    current: { pidStartedAt: startedAt, pgid: pid, parentPid, command },
    parentStartedAt: parentStartedAt ?? '',
  };
}

async function posixProcessFacts(pid: number): Promise<RawProcessFacts | null> {
  const [pidStartedAt, pgidRaw, parentRaw, command] = await Promise.all([
    psValue(pid, 'lstart'),
    psValue(pid, 'pgid'),
    psValue(pid, 'ppid'),
    psValue(pid, 'command'),
  ]);
  const parentPid = Number.parseInt(parentRaw, 10);
  const pgid = Number.parseInt(pgidRaw, 10);
  if (
    !pidStartedAt ||
    !command ||
    !Number.isSafeInteger(parentPid) ||
    !Number.isSafeInteger(pgid)
  ) {
    return null;
  }
  return { pidStartedAt, pgid, parentPid, command };
}

class SystemProcessInspector implements ProcessInspector {
  async inspect(pid: number): Promise<ProcessIdentity | null> {
    if (!Number.isSafeInteger(pid) || pid <= 0) return null;
    // `ps` does not exist on Windows; without a native equivalent the store
    // would report every process as unidentifiable and the server would
    // refuse to start rather than degrade its ownership guarantee.
    try {
      if (process.platform === 'win32') {
        const facts = await windowsProcessFacts(pid);
        if (facts === null) return null;
        return {
          pid,
          pidStartedAt: facts.current.pidStartedAt,
          pgid: facts.current.pgid,
          parentPid: facts.current.parentPid,
          parentStartedAt: facts.parentStartedAt,
          commandDigest: digest(facts.current.command),
        };
      }
      const current = await posixProcessFacts(pid);
      if (current === null) return null;
      const parentStartedAt =
        current.parentPid > 0
          ? ((await posixProcessFacts(current.parentPid))?.pidStartedAt ?? '')
          : '';
      return {
        pid,
        pidStartedAt: current.pidStartedAt,
        pgid: current.pgid,
        parentPid: current.parentPid,
        parentStartedAt,
        commandDigest: digest(current.command),
      };
    } catch (error) {
      // Preserve the lease on process-inspection uncertainty across both Windows
      // and POSIX. Only an explicit no-such-process absence authorizes reclaim.
      if (process.platform !== 'win32' && isPosixNoSuchProcessError(error)) {
        return null;
      }
      throw new Error(`process_identity_unavailable:${pid}`, { cause: error });
    }
  }
}
class SystemSignalSender implements SignalSender {
  async signal(pid: number, signal: NodeJS.Signals): Promise<void> {
    process.kill(pid, signal);
  }
}

export class LifecycleLeaseStore {
  readonly root: string;
  private readonly inspector: ProcessInspector;
  private readonly sender: SignalSender;
  private readonly now: () => number;
  private readonly wait: (milliseconds: number) => Promise<void>;
  private readonly graceMs: number;

  constructor(options: StoreOptions = {}) {
    this.root = resolve(
      options.root ??
        process.env.DAIHARNESS_MCP_LEASE_ROOT ??
        join(homedir(), '.daiharness', 'runtime', 'mcp-leases'),
    );
    this.inspector = options.inspector ?? new SystemProcessInspector();
    this.sender = options.sender ?? new SystemSignalSender();
    this.now = options.now ?? Date.now;
    this.wait =
      options.wait ??
      ((milliseconds) => new Promise((resolveWait) => setTimeout(resolveWait, milliseconds)));
    this.graceMs = options.graceMs ?? 1_000;
  }

  async inspectCurrent(pid = process.pid): Promise<ProcessIdentity> {
    const identity = await this.inspector.inspect(pid);
    if (identity === null) throw new Error(`process_identity_unavailable:${pid}`);
    return identity;
  }

  async acquire(input: AcquireInput): Promise<LifecycleLease> {
    if (
      !input.workspaceId ||
      !input.sessionId ||
      input.ttlMs < 0 ||
      !/^[0-9a-f]{64}$/.test(input.identity.commandDigest)
    ) {
      throw new Error('invalid_lease_input');
    }
    return this.withLock('mcp-admission', async () => {
      const now = this.now();
      const lease: LifecycleLease = {
        schema: LEASE_SCHEMA,
        leaseId: `mcp-${randomBytes(16).toString('hex')}`,
        ownerToken: randomBytes(32).toString('hex'),
        version: 1,
        workspaceId: input.workspaceId,
        sessionId: input.sessionId,
        identity: { ...input.identity },
        commandDigest: input.identity.commandDigest,
        issuedAtMs: now,
        expiresAtMs: now + input.ttlMs,
        inFlight: input.inFlight ?? 0,
        status: 'open',
      };
      await this.atomicWrite(lease);
      return lease;
    });
  }

  async handoff(
    leaseId: string,
    ownerToken: string,
    version: number,
    sessionId: string,
  ): Promise<LifecycleLease> {
    assertLeaseId(leaseId);
    return this.withLock(leaseId, async () => {
      const current = await this.requireLease(leaseId);
      if (current.ownerToken !== ownerToken) throw new Error('owner_mismatch');
      if (current.version !== version) throw new Error('version_mismatch');
      if (current.status !== 'open') throw new Error('closed');
      const next: LifecycleLease = {
        ...current,
        ownerToken: randomBytes(32).toString('hex'),
        version: current.version + 1,
        sessionId,
        handoff: {
          fromSessionId: current.sessionId,
          toSessionId: sessionId,
          atMs: this.now(),
        },
      };
      await this.atomicWrite(next);
      return next;
    });
  }

  async release(leaseId: string, ownerToken: string, version: number): Promise<ReleaseResult> {
    assertLeaseId(leaseId);
    return this.withLock(leaseId, async () => {
      const current = await this.readLease(leaseId);
      if (current === null) return 'unowned';
      if (current.ownerToken !== ownerToken) return 'owner_mismatch';
      if (current.version !== version) return 'version_mismatch';
      if (current.status === 'closed') return 'closed';
      await this.atomicWrite({
        ...current,
        version: current.version + 1,
        status: 'closed',
        inFlight: 0,
      });
      return 'released';
    });
  }

  async reap(leaseId: string, ownerToken: string): Promise<ReapResult> {
    assertLeaseId(leaseId);
    return this.withLock(leaseId, () => this.reapWithinLock(leaseId, ownerToken));
  }

  private async reapWithinLock(leaseId: string, ownerToken: string): Promise<ReapResult> {
    const initial = await this.readLease(leaseId);
    if (initial === null) return 'unowned';
    if (initial.ownerToken !== ownerToken) return 'owner_mismatch';
    if (initial.status !== 'open') return 'closed';
    if (initial.inFlight > 0) return 'in_flight';
    if (!hasBoundCommandIdentity(initial)) return 'identity_mismatch';

    const observed = await this.inspector.inspect(initial.identity.pid);
    if (observed === null) {
      await this.closeWithinLock(initial);
      return 'dead_reclaimed';
    }
    if (!sameIdentity(initial.identity, observed)) return 'identity_mismatch';
    if (this.now() < initial.expiresAtMs) return 'not_expired';

    const beforeTerm = await this.readLease(leaseId);
    const termIdentity = await this.inspector.inspect(initial.identity.pid);
    const termStatus = this.validateSignalTarget(beforeTerm, initial, ownerToken, termIdentity);
    if (termStatus !== null) return termStatus;

    await this.sender.signal(initial.identity.pid, 'SIGTERM');
    await this.wait(this.graceMs);

    const afterTerm = await this.inspector.inspect(initial.identity.pid);
    if (afterTerm !== null) {
      const beforeKill = await this.readLease(leaseId);
      const killIdentity = await this.inspector.inspect(initial.identity.pid);
      const killStatus = this.validateSignalTarget(beforeKill, initial, ownerToken, killIdentity);
      if (killStatus !== null) return killStatus;
      await this.sender.signal(initial.identity.pid, 'SIGKILL');
    }
    const final = await this.readLease(leaseId);
    if (final === null || final.ownerToken !== ownerToken || final.version !== initial.version) {
      return 'owner_mismatch';
    }
    if (final.status !== 'open') return 'closed';
    await this.closeWithinLock(final);
    return 'reaped';
  }

  async reconcile(): Promise<Array<{ leaseId: string; result: ReapResult | 'reconcile_error' }>> {
    return this.withLock('mcp-admission', async () => {
      await this.ensureRoot();
      const entries = await readdir(this.root, { withFileTypes: true });
      const leaseIds = entries
        .filter((entry) => entry.isFile() && /^mcp-[a-f0-9]{32}\.json$/.test(entry.name))
        .map((entry) => entry.name.slice(0, -'.json'.length))
        .sort();
      const results: Array<{ leaseId: string; result: ReapResult | 'reconcile_error' }> = [];
      for (const leaseId of leaseIds) {
        const lease = await this.readLease(leaseId);
        if (lease === null) continue;
        if (lease.status !== 'open') {
          if (this.now() - lease.issuedAtMs > 3_600_000) {
            try {
              await unlink(this.leasePath(leaseId));
            } catch {
              // An expired lease file another sweeper already removed is fine.
            }
          }
          continue;
        }
        try {
          // Startup must not wait behind another owner's lease lock. The same
          // guarded reaper still handles every lease whose lock we acquire.
          const result = await this.withLock(
            leaseId,
            () => this.reapWithinLock(leaseId, lease.ownerToken),
            false,
          );
          results.push({ leaseId, result });
        } catch {
          results.push({ leaseId, result: 'reconcile_error' });
        }
      }
      return results;
    });
  }

  private validateSignalTarget(
    current: LifecycleLease | null,
    initial: LifecycleLease,
    ownerToken: string,
    observed: ProcessIdentity | null,
  ): ReapResult | null {
    if (current === null) return 'unowned';
    if (current.ownerToken !== ownerToken || current.version !== initial.version) {
      return 'owner_mismatch';
    }
    if (current.status !== 'open') return 'closed';
    if (current.inFlight > 0) return 'in_flight';
    if (
      !hasBoundCommandIdentity(current) ||
      !sameIdentity(current.identity, initial.identity) ||
      observed === null ||
      !sameIdentity(initial.identity, observed)
    ) {
      return 'identity_mismatch';
    }
    return null;
  }

  private async closeWithinLock(lease: LifecycleLease): Promise<void> {
    await this.atomicWrite({
      ...lease,
      version: lease.version + 1,
      status: 'closed',
      inFlight: 0,
    });
  }

  private leasePath(leaseId: string): string {
    return join(this.root, `${assertLeaseId(leaseId)}.json`);
  }

  private async ensureRoot(): Promise<void> {
    await mkdir(this.root, { recursive: true, mode: 0o700 });
    await chmod(this.root, 0o700);
  }

  private async readLease(leaseId: string): Promise<LifecycleLease | null> {
    try {
      const filePath = this.leasePath(leaseId);
      const info = await lstat(filePath);
      if (info.isSymbolicLink() || !info.isFile() || info.size > MAX_LEASE_BYTES) {
        return null;
      }
      const flags = fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0);
      const handle = await open(filePath, flags);
      try {
        const opened = await handle.stat();
        if (
          !opened.isFile() ||
          opened.dev !== info.dev ||
          opened.ino !== info.ino ||
          opened.size > MAX_LEASE_BYTES
        ) {
          return null;
        }
        const buffer = Buffer.allocUnsafe(MAX_LEASE_BYTES + 1);
        let totalRead = 0;
        while (totalRead <= MAX_LEASE_BYTES) {
          const { bytesRead } = await handle.read(
            buffer,
            totalRead,
            buffer.length - totalRead,
            null,
          );
          if (bytesRead === 0) break;
          totalRead += bytesRead;
        }
        if (totalRead > MAX_LEASE_BYTES) return null;
        const parsed = JSON.parse(buffer.subarray(0, totalRead).toString('utf8')) as LifecycleLease;
        return parsed.schema === LEASE_SCHEMA ? parsed : null;
      } finally {
        await handle.close();
      }
    } catch {
      return null;
    }
  }

  private async requireLease(leaseId: string): Promise<LifecycleLease> {
    const lease = await this.readLease(leaseId);
    if (lease === null) throw new Error('unowned');
    return lease;
  }

  private async atomicWrite(lease: LifecycleLease): Promise<void> {
    await this.ensureRoot();
    const destination = this.leasePath(lease.leaseId);
    const temporary = `${destination}.tmp-${randomBytes(8).toString('hex')}`;
    const handle = await open(temporary, 'wx', 0o600);
    try {
      await handle.writeFile(JSON.stringify(lease));
      await handle.sync();
    } finally {
      await handle.close();
    }
    await chmod(temporary, 0o600);
    await rename(temporary, destination);
    // The rename above is already atomic. Syncing the containing directory is
    // an extra durability barrier that Windows does not offer: opening a
    // directory handle, or fsync on one, fails with EPERM/EISDIR there.
    try {
      const directory = await open(this.root, 'r');
      try {
        await directory.sync();
      } finally {
        await directory.close();
      }
    } catch (error) {
      const code = (error as NodeJS.ErrnoException).code;
      if (code !== 'EPERM' && code !== 'EISDIR' && code !== 'EACCES') throw error;
    }
  }

  private async withLock<T>(
    leaseId: string,
    action: () => Promise<T>,
    waitForLock = true,
  ): Promise<T> {
    assertLockId(leaseId);
    await this.ensureRoot();
    const lockPath = join(this.root, `${leaseId}.lock`);
    let handle;
    const retryDelayMs = 5;
    const maxAttempts = waitForLock
      ? Math.max(20, Math.ceil((this.graceMs + 1_000) / retryDelayMs))
      : 1;
    for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
      try {
        handle = await open(lockPath, 'wx', 0o600);
        break;
      } catch (error) {
        const code = (error as NodeJS.ErrnoException).code;
        // Create-new can report a sharing violation while Windows finishes
        // unlinking an owned lock. Retry only within the existing bound; never
        // enter the critical section without obtaining the exclusive handle.
        const windowsSharingViolation =
          process.platform === 'win32' && (code === 'EPERM' || code === 'EACCES');
        if (!waitForLock || (code !== 'EEXIST' && !windowsSharingViolation)) throw error;
        if (code === 'EEXIST') {
          try {
            const lockStat = await lstat(lockPath);
            if (this.now() - lockStat.mtimeMs > Math.max(10_000, this.graceMs * 5)) {
              await unlink(lockPath);
              continue;
            }
          } catch {
            // Ignore race if lock was already removed
          }
        }
        await this.wait(retryDelayMs);
      }
    }
    if (handle === undefined) throw new Error('lease_lock_timeout');
    const owned = await handle.stat();
    let actionFailed = false;
    try {
      return await action();
    } catch (error) {
      actionFailed = true;
      throw error;
    } finally {
      await handle.close();
      try {
        const current = await lstat(lockPath);
        if (!current.isFile() || current.dev !== owned.dev || current.ino !== owned.ino) {
          // eslint-disable-next-line no-unsafe-finally -- a lost lock must surface, caught just below
          throw new Error('lease_lock_ownership_changed');
        }
        await unlink(lockPath);
      } catch (error) {
        // Never remove a replacement owner's lock or hide the action failure.
        // eslint-disable-next-line no-unsafe-finally -- only when the action itself succeeded
        if (!actionFailed) throw error;
      }
    }
  }
}

export async function removeClosedLeaseFile(root: string, leaseId: string): Promise<void> {
  assertLeaseId(leaseId);
  const path = join(resolve(root), `${leaseId}.json`);
  await rm(path, { force: true });
}
