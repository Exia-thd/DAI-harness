## Context

The previous ports moved `skills/` and named directories. This one covers the
rest of the tree: about 1,450 upstream paths, synced with the per-file
three-way merge tool against the last common base. Of these, 315 were new, 55
fast-forwarded, 297 merged cleanly and 85 conflicted. A further 72 were excluded
up front as not-ported-by-design.

## Decisions

**One merge pass, explicit deferrals.** Splitting four hundred files into a
dozen sequential commits would cost a full local CI run per commit (about 70
minutes each) and leave the tree inconsistent in between. The merge lands as
one change. Families that cannot run on DAI Harness as upstream wrote them are
taken out whole: every file in the family, every reference to it from merged
files, and its entries in manifests. No family stays half-adapted.

**DAI's own subsystems win conflicts.** Where DAI Harness has its own design (the evidence gate, the memory layer, the Windows primitives in
`secure_paths`/`process_census`, the host runtime, the hook installer), the
DAI file is kept whole rather than hunk-merged. A partial merge there produced
code that referenced upstream helpers that did not exist (`KEYLESS_TRUST_LIMITATION`, `windows_escalation`).

**Upstream's Windows host modules are added, not substituted.** New upstream
code (game-test runtime, skill evaluation, Pi governor) imports
`windows_job_client`, `windows_processes` and friends. These come in as new
files. DAI's existing modules are not rewired to them.

**GitNexus stays out.** Merged files that would have re-introduced a GitNexus
adapter, test or doc reference are pointed at the DAI memory layer
(`dai_memory`) instead. Auto-bootstrap, which requires a GitNexus index, is
deferred.

**Payment code waits for a DEEP review.** The mobile monetization runtime
handles purchase entitlements; the kernel makes any such work HARD and DEEP.
It is removed from this change in full (template runtime, CLI commands, tests,
build copy step).

**Names.** The upstream CLI binary, its envelopes and its completion files map
to `dai`. Server names compared at runtime use DAI's registered
`dai-harness`. The rename rules gained these mappings so later ports apply
them automatically.

Schema and namespace identifiers follow DAI's existing spelling:
`dai-harness-<name>/vN`, not the `daiharness-` form the rename rules first
produced. Twenty upstream schemas already existed in DAI under the hyphenated
name (evaluation scenarios, receipts, the review namespace, the runtime hook
key), so the unhyphenated form would have been rejected at runtime. The three
schemas DAI itself writes unhyphenated (harness adapter, slop check, turn
baseline) are unchanged.

**Tests follow their subject.** An upstream test of a module DAI keeps as its
own (local CI, stop gate, evidence core, recurrence memory, hook installer,
host runtime, plugin routing) tests code that is not in this tree, so it is
not taken. DAI's existing test of that module stays. A test DAI already had
keeps DAI's version where upstream's edits assert upstream-only behaviour.

**Configuration stays DAI's.** `.production-grade.yaml` keeps DAI's model
routing. Upstream's file pins its owner's model map and turns Pi delegation on
by default; only the per-tier Claude effort levels, which the agent files
already declare, are taken.

## Risks

- New upstream tests may assume upstream's versions of deferred subsystems.
  These are triaged per test: fixed when the gap is naming or platform,
  otherwise listed with the deferred family.
- Capability-gated skips (symlink creation on Windows) are disclosed, not
  hidden.
