# Adding a server

Read [`CLAUDE.md`](../CLAUDE.md) first — it states the rules. This is the checklist.

The reference server is `servers/props/`. Copy its structure rather than inventing one; the
variance between servers should be in what they compute, not in how they are shaped.

## Before you write anything

1. **Check it is not already a Chemclaw3 capability.** The exclusion table is in `CLAUDE.md`. A
   second implementation of a capability is a second answer to one question.
2. **Check it can work with no egress.** If the value depends on a live third-party API, the module
   is rejected or redesigned around a snapshot. There is no third option.
3. **Claim a name and a port in `MODULES.md`,** in this same pull request. The name is used four
   times and they must match: directory, package suffix, manifest `name:`, and the key Chemclaw3
   addresses it by.
4. **Decide whether the tool is request/response or orchestration** — not how long it takes:
   duration is not the property this fleet promises, and `servers/calc` runs CREST searches that
   take hours.

   The property is **statelessness**: a tool takes its arguments, computes, and returns. It holds no
   job record, offers no resumption, and if it is interrupted the caller simply calls again. A
   *composite* — optimise, take a Hessian, displace along the imaginary mode, repeat — is a loop
   with state, and the giveaway is that **its key names its own output**, so a caller cannot ask
   "have I computed this?" before running it. That belongs in Chemclaw3 as a durable job; its
   *parts* belong here, each separately keyed.

   `compute_thermochemistry` is the worked example and it went both ways before it settled: it was
   ported, found to be underivable, nearly deleted outright, and finally **decomposed** —
   `relax_structure` + `compute_hessian` here, the RRHO partition functions and the refinement loop
   in Chemclaw3. The measurement that decided it: repeating thermochemistry in Chemclaw3 costs
   0.007 s against 0.816 s cold for ethanol and 0.012 s against 3.273 s for ethyl acetate, two
   orders of magnitude that come entirely from the *nested* caches. Shipping the composite would
   have converted every repeat into a full recompute; decomposed, every one of those hits still
   hits.

   So a slow tool is fine and a stateful one is not. What a slow tool owes the fleet:

   - a **bound on its input** so the cost cannot run away unpriced;
   - a `request_timeout` in its manifest that states the real budget rather than inheriting a
     habitual one and dying mid-calculation;
   - a docstring that tells the model what it is asking for;
   - a `calculation_key`-style probe, if a caller is expected to cache it;
   - and a **ceiling on how much of it may run at once**, refused promptly rather than queued. This
     is not the first bullet again: `servers/calc` bounded every individual call's atom count and
     its wall clock and still had no answer for twenty of them arriving together on an image that
     pins one thread per calculation. Queueing is the wrong answer for a tool this slow — the held
     call comes back after `request_timeout` has expired — so a full server refuses, in a message
     naming the ceiling and the setting that raises it. **Count what the pod actually spends, not
     calls**: that same ceiling was derived from the `OMP_NUM_THREADS=1` pin and then applied to a
     CREST search, whose scrubbed child environment never inherits it and which is told to use four
     threads — so four admitted searches were sixteen runnable threads on a four-core pod, measured
     at 4.2x the wall clock of one alone. A tool that spawns a subprocess is charged what it
     spawns. See `servers/calc/src/chemclaw_mcp_calc/engine/admission.py`.

     **A fan-out is charged too, and it is the easier one to miss.** `servers/rxnpredict`'s two
     consensus tools `asyncio.gather` over every enabled predictor, each offloading its own forward
     pass — measured, six worker threads in flight for one tool call — so a call-counting ceiling
     there under-counts by a number the *deployment's* model list decides. And where a torch model
     is involved, one of those threads is itself `torch.get_num_threads()` wide, which torch takes
     from the machine's physical cores rather than from the container's cgroup. Read the width at
     call time rather than assuming it.

     **Whether a tool is gated is not the manifest's `read_only`/`state_changing` split**, even
     though `servers/calc` derives it from exactly that. Every `servers/chem` tool is `read_only` and
     correctly so — drawing a molecule or enumerating its tautomers changes nothing — and seven of
     them (`render_structure`, `describe_topology` and the heavy enumerations) cost up to seconds of
     CPU on a legal molecule and share a ceiling. Cost and mutability are different
     axes. What every server here does instead is derive the gated set from its *served* surface and
     name the ungated exceptions, so a heavy tool added next year is gated or its `test_admission.py`
     says so.

     **Deciding you need no ceiling is an answer this checklist now collects**, because it used to
     be one nobody asked for: most of the servers then built shipped `engine/admission.py` and the
     rest were exempt by judgement in prose, so a new one arrived with that same shape and passed
     every test here. `tests/test_fleet_manifests.py::test_every_server_either_bounds_its_concurrency_or_argues_why_it_need_not`
     is what asks; the exemption goes in `CEILING_IS_ARGUED_ABSENT` beside it, carrying the
     measurement rather than the adjective, and a second test deletes it the day the server grows a
     ceiling after all. See
     `D-2026-09-15-the-eighth-server-arrived-with-the-shape-the-backlog-predicted`.

     **What you gate, the manifest queues.** A server Chemclaw3's agent calls (one in `manifests/`)
     lists its gated tools under `endpoint.queued:`, so a full pod becomes a short wait in
     Chemclaw3's queue rather than a refusal in a chemist's turn — and refuses with
     `Admission.refuse(...)`, whose `[<server>-at-capacity]` head is what that queue retries on.
     `tests/test_fleet_manifests.py::test_a_server_queues_exactly_what_it_gates` holds the two lists equal.

5. **You do not write a ceiling on sessions.** `mcp_server_kit` bounds those for every server at
   `MCP_MAX_SESSIONS`, because a session is the transport's object rather than a capability's: it
   costs the same measured 56.6 kB whatever the server serves, and no tool body can see it. Nothing
   to add per server, and nothing to set in a deployment — the default is derived from the smallest
   pod this fleet ships. See
   `packages/mcp_server_kit/src/mcp_server_kit/sessions.py` and
   `D-2026-09-12-a-session-is-memory-nobody-counted`.

6. **Every bound you *do* write is read with `mcp_server_kit.limits.env_bound`, never with a bare
   `int(os.environ.get(...))`.** It takes the variable's name, this server's `default`, the
   `minimum` below which the bound cannot work, and one `consequence` clause in your own words —
   and it refuses at **import**, naming the variable, the value it saw and the floor, because a pod
   that starts and then refuses every request is worse than one that will not start. Eight of this fleet's bounds did not have that
   check and six of them accepted `0` outright; `D-2026-09-16-a-bound-with-no-off-refuses-at-import-in-one-place`
   has the set and the measurement. Two things follow for a new server: the floor is **yours** to
   declare and is not always `1` (`chem`'s render size is a canvas in pixels, floored at RDKit's own
   `minFontSize`), and using the helper is what puts the variable into
   `tests/test_fleet_deploy.py::numeric_env_bounds`, the inventory that stops a deployment moving your
   bound without an argued row. A bound read any other way is in neither check.

## The files

A server's deployment is not a directory of its own: it is an entry in
`deploy/helm/chemclaw-fleet/values.yaml` (step 4 below), rendered by the one chart.

```
servers/<name>/
├── connector.yaml               # a link to the packaged manifest (below); every tool classified once
├── pyproject.toml               # this server's dependency closure and nobody else's
├── Containerfile                # rootless, dataset baked in, no credential for anything external
├── README.md                    # what it serves, the exact artifact it reads, and who refreshes it
├── src/chemclaw_mcp_<name>/
│   ├── engine/                  # pure computation — no FastAPI, no MCP, no network
│   ├── tools.py                 # the MCPServer surface
│   ├── app.py                   # connector_app(server, name=..., token_env=...)
│   └── data/                    # records + dataset.json
└── tests/
    ├── test_dataset.py          # the corpus validated against itself
    ├── test_tools.py            # what the tools answer, and what they refuse
    ├── test_no_egress.py        # three lines; see props
    └── test_server.py           # real socket, real handshake, the manifest mirror, and
                                 #   assert_bearer_is_enforced on every arm of the credential
```

The manifest is owned by `packages/chemclaw_contracts`, which publishes it to Chemclaw3. Write it
there, in the directory that says what the server *is*, and link to it — never copy it:

```sh
P=packages/chemclaw_contracts/src/chemclaw_contracts
mkdir -p $P/manifests/<name>                                       # a connector Chemclaw3 dials
$EDITOR $P/manifests/<name>/connector.yaml
ln -s ../../$P/manifests/<name>/connector.yaml servers/<name>/connector.yaml
mkdir -p manifests/<name>
ln -s ../../servers/<name>/connector.yaml manifests/<name>/connector.yaml
```

`manifests/` holds only connectors, and Chemclaw3 enables everything it discovers there. If the new server is **not** something the agent should see
as tools — a backend called from inside Chemclaw3's own code, or primitives for a background drain
— the manifest goes in `manifests_internal/` of the package instead, declares `mount: backend`, and
is linked from `manifests-internal/`:

```sh
mkdir -p $P/manifests_internal/<name> manifests-internal/<name>    # reached by configuration only
ln -s ../../$P/manifests_internal/<name>/connector.yaml servers/<name>/connector.yaml
ln -s ../../servers/<name>/connector.yaml manifests-internal/<name>/connector.yaml
```

That key is refused by Chemclaw3's `extra="forbid"` manifest model, which is the point: a deployment
that mounts the directory anyway gets a startup error naming the file rather than an agent whose
tool surface quietly changed. A connector's manifest must carry no `mount:` key at all, for the same
reason. `tests/test_fleet_manifests.py` checks both directions.

## The contract version

Every `connector.yaml` declares `contract_version: MAJOR.MINOR.PATCH`; the server's `/healthz`
reports the same string, read from the packaged manifest (`tests/test_fleet_contract_version.py`),
and Chemclaw3 compares the two when a session opens (a manifest without one reads as unknown, never a refusal).
It versions what a consumer codes against: the tools, their arguments and answers, and the text the
model reads. Bump it in the commit that changes any of those:

| Change | Bump |
| --- | --- |
| A tool removed or renamed; an argument removed, renamed, retyped or newly required; a default changed; an answer field removed or retyped | **major** |
| A tool, optional argument or answer field added; a tool or argument description rewritten (the model reads it, so it is part of the contract) | **minor** |
| Nothing a consumer can see: a bug fix behind an unchanged surface | **patch** |

A backend (`calc`, `rxnlabel`) also owns typed request and response models in
`chemclaw_contracts.calc` / `.rxnlabel`; `servers/<name>/tests/test_contract.py` fails when a served
schema drifts from them, so the bump and the model change in one commit. The package's own
`__version__` (the release tag `contracts-vX.Y.Z`) rises with the largest bump of any manifest it
carries. `D-2026-10-08-the-fleet-publishes-its-contracts-as-a-pinned-git-package` has how a
consumer takes a release.

**A backend is also served as `POST /rpc/<tool>`.** Pass its request models to the app —
`connector_app(server, name=..., token_env=..., rpc=<NAME>_REQUESTS)` — and its `test_server.py`
calls `assert_rpc_bearer_is_enforced` and `assert_rpc_agrees_with_mcp` beside the MCP checks
(`tests/test_fleet_auth.py` requires both); `tests/test_fleet_rpc.py` needs one deterministic call
per backend in its `PARITY` table. A transport added to a server is a **minor** bump, removed a
**major** one (`D-2026-10-14-backends-speak-typed-http-json-beside-mcp-for-one-release`).

## The dataset

**A server with no dataset is possible and `calc` is the first one** — every number it returns is
computed from its dependencies' own compiled parameters (tblite's GFN Hamiltonians, RDKit's Crippen
and QED tables) rather than read from a corpus, so there is no `data/` and no `test_dataset.py`. The
obligation does not disappear with the file; it moves. What replaces "validate the corpus against
itself" is **proving the computation needs nothing from outside the process**, which
`servers/calc/tests/test_no_egress.py` does by running one of each kind of calculation with the
egress guard armed. The failure being ruled out is the one a numerical library can produce: fetching
parameters, model weights or a licence check on first use.

`data/dataset.json` needs every field `mcp_server_kit.datasets.DatasetManifest` declares — `name`,
`version`, `licence`, `retrieved_from`, `description`, `sha256`, `refresh_owner` and
`refresh_cadence` — and `load_dataset` refuses without them. Compute the checksum with `sha256sum`
and paste it; the loader verifies it on every start. `refresh_owner` is `team:<slug>` or
`role:<slug>`, never a person, and `refresh_cadence` is an ISO 8601 duration in whole months or
years (`P12M`): who goes back to the source, and how often.

**A source whose terms forbid redistribution is not a source, however complete it is.** Read the
terms before the data, and record them in `licence`. The standing case is **GESTIS**, which
prohibits transfer into other information systems: no corpus in this fleet is vendored from it, and
`ghs` is built on PubChem LCSS and ECHA C&L instead. A hazard corpus is exactly what gets "improved"
later by reaching for the most complete source available, so the server that vendors one says in its
own README which source it may not use and why — the catalogue is not where the next contributor
looks (`D-2026-09-26-gestis-is-not-a-source-and-the-reason-outlives-the-build`).
`tests/test_fleet_data.py::test_no_corpus_is_vendored_from_gestis_and_a_built_ghs_says_why` holds both
halves.

**A source under a share-alike licence is a corpus with obligations, not a refusal.** `servers/chembl`
vendors an adaptation of ChEMBL (CC BY-SA 3.0) and is the pattern: the manifest's `licence` names the
licence, its URL and that the file is an adaptation; every answer carries the credit, release, source
and changes as a structured field the tests assert; the README says what redistributing the image
redistributes and states the sui generis database-right caveat; a corpus too large for this
repository is built into the image from a checksum-pinned source by a script in `scripts/`, with a
small fixture committed (`D-2026-10-23-chembl-is-vendored-only-as-share-alike-data-after-legal-review`).
`tests/test_fleet_data.py::test_a_share_alike_corpus_is_attributed_and_the_licence_is_named` holds it
for any later corpus.

**Then make the corpus validate itself.** This is the part most worth the effort, and `props`
shows the pattern: CAS check digits, molecular weight against formula, and Antoine constants against
the tabulated boiling point are all pairs of *independently written* numbers that must agree, so a
transposed digit fails a test instead of answering a question. Find the equivalent for your data
before falling back to "it was reviewed once".

## Observability

**This section exists because its absence was the cause.** The checklist you are reading never
mentioned logging, metrics or monitoring, and the result was measurable: across the whole fleet as
it then stood, ten metric series (all ten `prometheus_client` built-ins), 26 log call sites in the
whole repository and not one of them recording a tool name, a duration or an outcome. Several
servers contained no log statement at all. Nobody skipped a step; there was no step.

Most of it you get for free and must not re-implement:

- **Logging is configured by the app `connector_app` returns** (`mcp_server_kit.logging`), from its
  `lifespan` and with `force=True` — because `MCPServer.__init__` has already called `basicConfig` by
  then, and because doing it in `connector_app` itself made reconfiguring the *importing* process's
  root logger a side effect of `import <your server>.app`. Never call `basicConfig`, `dictConfig`
  or `setLevel` in a server: `MCP_LOG_LEVEL`, `MCP_LOG_FORMAT` and `MCP_LOG_JSON` are the knobs,
  and a module just does `logging.getLogger(__name__)`.
- **Every record carries the caller** — actor, session and correlation id, stamped onto the record
  by `ContextFilter` — and every credential this process holds is already scrubbed from the
  message, the traceback, the `extra=` fields and logging's own error diagnostic. Do not format an
  identifier into a message by hand.

  **What a *rendered line* shows is a format question, and the two are not the same claim.** The
  default text format is `[%(correlation)s/%(session)s]`, so the actor is on the record and not in
  the line; `MCP_LOG_JSON=true` publishes all three as `correlation_id`, `session_id` and `actor`,
  which is the shape Chemclaw3's log stack parses and what a deployment should set.
- **Every tool call is already counted and timed**, by server, tool and `ok`/`refused`/`failed`.
  Do not add a per-tool counter in a server; it would be a second answer to one question.

What a *new server* still owes:

1. **A `readiness` callable**, if the server has anything to be unready about — a corpus, a binary,
   a compiled rule table. It loads what the first tool call would load and returns the `Dataset`s
   it verified; `connector_app` answers 503 with the reason when it raises. Without one `/healthz`
   is a constant 200, which is how a pod with a corpus that failed its checksum passes the kubelet
   probe, takes traffic and fails every call.

   **Run the thing, do not merely name it**, and prove that by breaking it: every server then built
   had a `readiness` callable and several of them still answered 200 with a real dependency broken
   (`D-2026-09-12-a-readiness-check-that-does-not-run-the-thing-is-not-a-readiness-check`). A probe
   that checks a component *constructed*, or that a version string could be *derived*, passes a
   component that builds and then fails on every call.

   **And decide what is permanent before you refuse.** Every Deployment's `readinessProbe` is on
   `/healthz` and its `livenessProbe` on `/livez`, and
   `tests/test_deploy_shape.py::test_liveness_and_readiness_do_not_share_a_route` holds both and
   their inequality. An unready answer sheds traffic and is undone by the next passing probe; only
   `/livez` can kill the container, and it consults nothing. A signal that flips under memory pressure must not reach
   either one as a refusal: refuse only for `mcp_server_kit.degradation.PERMANENT_CAUSES`, count the
   rest, and answer 200 with `degraded` naming a transient cause
   (`D-2026-09-13-a-probe-that-can-kill-the-pod-is-not-a-readiness-probe`).
2. **A metric for every way this server can answer with less than it was built to answer with.**
   `mcp_server_kit.degradation` is the fleet-wide one: `record(server=..., component=..., cause=...)`
   on any path that catches an exception and returns an answer anyway, with `classify(exc)` for the
   cause. It exists because four such paths shipped with a log line and no counter, so a pod whose
   weights had vanished scraped identically to a pod being asked easy questions — and because
   `EgressForbidden` is an `OSError`, which means a swallowed one is how the no-egress posture goes
   quietly missing. **An answer that is short of a component must say so to the model as well**, in
   a field of its own; `servers/rxnlabel`'s `degraded` and its `namer@failed` version stamp are the
   worked example, and the stamp matters because a degraded row carrying a healthy pod's version is
   a row nothing will ever re-derive.

   Beside that, **a metric for anything expensive the server can do to itself** — a killed
   subprocess, a spent budget, a resource limit firing. `servers/calc/src/chemclaw_mcp_calc/engine/metrics.py` and its
   `pyexec` sibling are the two worked examples. The rule for a label is the one
   in `packages/mcp_server_kit/metrics.py`: `/metrics` is unauthenticated, so **never** an actor, a
   session, a correlation id or a tool argument, and never a value a caller chooses unless it is
   clamped to a set this repository defines.
3. **A log line on every branch that ends a run early.** The test is whether an operator could tell
   your three failure modes apart from the log alone. A timeout that only raises is invisible: the
   exception is a `RuntimeError`, so it arrives at `connector_app` as "a tool raised an unexpected
   exception", which is what a genuine bug looks like.
4. **`deploy/helm/chemclaw-fleet/values.yaml`**, one entry under `servers`, copied from a server
   whose cost shape resembles yours: the `port` (the one `MODULES.md` gives you), `requestTimeout`
   (the manifest's `request_timeout`), `resources`, and only the keys where you differ from
   `defaults`. The chart renders the Deployment, Service, ServiceMonitor, NetworkPolicy, HPA and PDB
   from it, and the rationale for each rule lives once, in `deploy/helm/chemclaw-fleet/templates/`.
   The checks are fleet-wide and need nothing from you: `tests/test_deploy_shape.py` requires every
   server in the tree to be in the table (and the table to hold nothing else), and holds each render
   to one shape — a PDB (a rollout or a drain is otherwise a 100% outage of that capability), an HPA
   (otherwise no capacity lever), a pod label equal to the NetworkPolicy's `podSelector` (otherwise
   the default-deny egress policy does not select the workload and the no-egress promise is void
   for it), the hardening fields (`runAsNonRoot`, `capabilities.drop: [ALL]`, `seccompProfile`,
   `automountServiceAccountToken: false`), and probes on `/healthz` and `/livez`.
   `tests/test_deploy.py` holds the port against the Containerfile and the manifest.
   `terminationGracePeriodSeconds` is **derived** rather than chosen — the manifest's own
   `request_timeout` plus a drain margin — because that is already the longest a caller waits.
   Set `writableRoot: true` only if the server writes at runtime (`calc`'s scratch, `pyexec`'s
   sandbox). `MCP_ALLOWED_HOSTS` is derived from the Service, so the DNS-rebinding guard on `/mcp`
   is told the new name without you writing it (`tests/test_deploy_shape.py::
   test_mcp_admits_the_host_its_own_service_is_dialled_by`;
   `D-2026-10-02-the-rebinding-guard-stays-on-and-is-told-the-service-name` has why the guard is
   told the name rather than switched off). Run `helm template deploy/helm/chemclaw-fleet` to read
   what you get.

## The tool docstrings

They are the prompt. For each tool:

- What is it for, in the words a chemist would use to ask for it.
- Every unit, on every argument and every returned field.
- What the answer is **not** evidence of.
- Where the number came from (`source`), and by which method when there is more than one.
- What it does when it does not know: refuse and name the corpus, never approximate.

## Before you open the pull request

```sh
make check          # lint + mypy --strict + the whole suite
make offline-run    # the same suite with the network taken away
```

Then wire it to a real Chemclaw3 checkout following [`integration.md`](integration.md) and ask the
agent a question only this server can answer. Confirm the tool was called — `source` in the answer
is the tell — and check `/readyz`, because an unreachable connector degrades silently rather than
erroring.

The suite already refuses a server that skips the credential proof: `test_server.py` must call
`mcp_server_kit.testing.assert_bearer_is_enforced` against the running fixture, and
`tests/test_fleet_auth.py::test_every_server_proves_its_bearer_check_against_a_running_server` is what
notices that it does not. Copy the call from any existing server — it needs the base URL, the
manifest and the token the fixture put in the environment, and it drives the anonymous caller, a
wrong token, a wrong scheme, the credential serving, and the declared variable unset.

Finally, update the documents an operator reads:

- `MODULES.md` — the status row, and the server's row in "What the built fleet costs to run";
- `docs/operations.md` §3 — its port, Service address, token variable and how Chemclaw3 reaches it;
- the server's own `README.md` — an **Operating it** section like every other server's: port and
  Service, token, the Chemclaw3 wiring, pod resources, every own environment variable with its
  default, what `/healthz` verifies, and its admission ceiling or why it has none.

**There is nothing to update in `CLAUDE.md`**: it holds no port table, and `MODULES.md` is the
registry and the only file the port tests read. If the agent should see the server's tools, the new manifest
reaches Chemclaw3 when its `chemclaw-contracts` pin moves to a commit carrying it, and the
connector's address and token settings are a pull request in that repository.
