# Rattle feasibility

**Status** · No Rattle binary was run. No browser, pass count or performance score is assigned to this language.

[Anthropic’s source release](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56) describes Rattle as a Rust-like language that supports proofs about functions. The 10× target in its README concerns the speed of compiling debug builds. It offers no estimate of page-load time.

The [build instructions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md#building-from-source) target x86-64 Linux. The authors estimate four to six hours on 12 cores with 32 GiB of RAM to bootstrap the compiler. This study ran on a 16 GiB machine with no Rattle compiler. The official [releases list](https://github.com/anthropics/rattle/releases) was empty at review. The [language guide](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/GUIDE.md#what-is-missing) lists gaps in starting processes, memory mapping and proving interactions with foreign code. Anthropic advises against deploying the research preview.

## First experiment

Can a small decision function reject ambiguous or stale reads? The independent harness would give it one immutable observation and ask whether the observation satisfies a local read request. This exercise needs no renderer, external calls, or proof of the browser’s internals.

Use unsigned 32-bit integers for all five inputs. Return 1 exactly when the following conditions all hold.

- Exactly one record matched.
- The observed record ID equals the requested ID.
- The observed revision equals the requested revision.

Otherwise return 0 and ask the caller to obtain another observation. Both zero and the maximum 32-bit value are legal IDs and revisions. Treat an observation with missing fields as an input error before calling the function.

The examples in [read-cases.csv](read-cases.csv) are acceptance cases for a future implementation. They specify a local decision only. The caller must separately establish that the revision is authoritative. Even a proved read decision cannot guarantee that a later click still has the same target. Never use this check as authorization to write.

A valid Rattle experiment needs a working compiler, the proof-enabled build, and a recorded result for each case. Time the decision separately from any browser workflow. A successful run would establish only what the function checked.
