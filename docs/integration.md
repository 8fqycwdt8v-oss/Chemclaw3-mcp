# Wiring a Chemclaw3 checkout to this fleet

Everything below is Chemclaw3's own mechanism, used as intended. No fork, no patch, no core edit.

## The contract, in one table

| Fact | Where it lives in Chemclaw3 |
| --- | --- |
| A bundle is any subdirectory of `connectors_dir` containing `connector.yaml`. `CHEMCLAW_CONNECTORS_DIR` is a `PATH`-style list; a name found in two directories is a **startup error** naming both files | `src/chemclaw/core/config/connectors.py` |
| Discovery is not enablement. `CHEMCLAW_CONNECTORS_ENABLED` narrows the set *and fixes its order* — tool order is part of the prompt | same file |
| A name listed there that no bundle provides is a **startup error**, not a silently missing capability | same file |
| Per-connector address override: `CHEMCLAW_CONNECTOR_URLS`, a JSON map. In Helm, `connectors.<name>.url` | `D-2026-08-09-a-connector-we-do-not-run` |
| Setting `connectors.<name>.url` is what says "this server is not ours to run": that bundle gets no Deployment and no Service | same ADR |
| A non-loopback `url` with `auth: {mode: none}` is refused by the manifest model | `connectors/manifest.py::HttpEndpoint` |
| Every tool must be classified exactly once as `read_only` or `state_changing` | `connectors/manifest.py`, D-167 |
| `make connector-validate` resolves every manifest against live code | Chemclaw3's `Makefile` |
| **An unreachable connector degrades silently** — its tools vanish from the turn and the model reasons from what remains | `connectors/transport.py` |

That last row is the one to plan around. A server that is down does not produce an error a chemist
will see; it produces an answer with less evidence behind it. Chemclaw3 reports it through
`/readyz` and the `chemclaw_connectors_unhealthy` gauge, and `CHEMCLAW_CONNECTORS_REQUIRED=true`
turns it into a hard failure — which is the right setting for a GxP deployment.

## How Chemclaw3 gets the manifests

Every fleet connector's `connector.yaml` (`chem`, `safety`, `rxnpredict`, `props`, `thermalsafety`,
`kinetics`, `unitops`, `suitability`, `chembl`, `ocsr`, `pyexec`) reaches Chemclaw3 as package data of
`chemclaw-contracts` (`packages/chemclaw_contracts`), which Chemclaw3 depends on at a pinned commit
(`D-2026-10-08-the-fleet-publishes-its-contracts-as-a-pinned-git-package`). Chemclaw3 holds no copy:
this repository is the single owner of each manifest, and Chemclaw3's default connectors directory
is the installed package's `manifests/` followed by its own bundles. For these connectors wiring is
an address and a token; nothing is mounted.

```toml
# Chemclaw3's pyproject.toml: pinned by commit until the release tag can be pushed
"chemclaw-contracts @ git+https://github.com/8fqycwdt8v-oss/Chemclaw3-mcp@<commit>#subdirectory=packages/chemclaw_contracts"
```

`uv lock` records the commit, so the image build is pinned and nothing is fetched at runtime. A
change to a manifest reaches Chemclaw3 when its pin moves to a commit carrying it.
`chemclaw_contracts.manifests_dir()` is the directory Chemclaw3 puts on `CHEMCLAW_CONNECTORS_DIR`
(connectors only); `chemclaw_contracts.calc` carries the argument models behind `remote.py`'s
hard-coded calls. Each server's `/healthz` reports the `contract_version` its manifest declares, so
the consumer can compare the two at session open.

`props`, `thermalsafety`, `kinetics`, `unitops`, `suitability`, `chembl`, `ocsr` and `pyexec` declare
`default_enabled: false`, because every bound connector's tool schemas are paid on every model call.
An empty `CHEMCLAW_CONNECTORS_ENABLED` binds none of them; an explicit list binds exactly what it
names, in that order, and replaces the default set, so a list that adds `props` has to name the rest
of the surface too. `calc` and `rxnlabel` are not connectors at all (below).

**One owner per name.** A connector name found in two directories on `CHEMCLAW_CONNECTORS_DIR` is a
startup error, so a copy of a fleet manifest cannot shadow the package's. To reach a fleet connector
at another address, set `CHEMCLAW_CONNECTOR_URLS` (Helm: `connectors.<name>.url`), which moves the
endpoint without replacing the manifest. A bundle directory with no `connector.yaml` still
contributes its `skills/` and `profiles/` to the connector of its name, which is how Chemclaw3's
`safety-screening` skill loads beside the fleet's `safety` manifest.
Chemclaw3's `tests/test_sibling_manifest_agreement.py` checks the installed package against this
tree.

## Local development

Run the server:

```sh
cd /path/to/Chemclaw3-mcp
make run-props                            # 127.0.0.1:8850, token defaults to `dev-token`
```

Point Chemclaw3 at it. The `props` manifest already names `http://127.0.0.1:8850/mcp` (every
manifest's loopback default is this fleet's dev port), so locally the token and the enablement are
all it needs:

```sh
cd /path/to/Chemclaw3
export CHEMCLAW_PROPS_TOKEN=dev-token     # the same variable the server verifies
export CHEMCLAW_CONNECTORS_ENABLED="<the connectors you want>:props"   # pathsep list; replaces the default set
# export CHEMCLAW_CONNECTOR_URLS='{"props":"http://127.0.0.1:8850/mcp"}'   # only for a non-default address

make connector-validate                   # the manifests resolve and are classified
uvicorn chemclaw.api.app:create_app --factory --host 127.0.0.1 --port 8000
```

For `pyexec` the manifest is already installed; enable it and give it a token:

```sh
export CHEMCLAW_CONNECTORS_ENABLED="<the connectors you want>:pyexec"
export CHEMCLAW_PYEXEC_TOKEN=dev-token
```

Then ask the agent something only this server can answer — *"what is the flash point of 2-MeTHF,
and what could replace dichloromethane in a plant?"* — and confirm the tool was **called**, not
recalled. The `source` field in the answer is the tell: it names the vendored dataset and its
licence.

### `calc` is not a connector Chemclaw3 dials — it is a backend behind `cached_compute`

**`calc`'s manifest is not in `manifests/`, and that is why `manifests_dir()` is safe to put on
`CHEMCLAW_CONNECTORS_DIR`.** It lives in `manifests-internal/` beside `rxnlabel`, the other server
Chemclaw3 reaches through plain configuration rather than discovery. The name `calc` is also
Chemclaw3's own bundle, which holds seven tools (`report_measurement`, `find_calculations`,
`list_artifacts`, `fetch_artifact`, `calculator_trust`, `calculator_outliers`,
`compute_thermochemistry`) and every `jobs:` entry that this server's partial port does not carry.
A `calc` manifest on the path is refused at startup.

The directory split is the first layer. The second is in the manifest itself: it declares
`mount: backend`, and Chemclaw3's `ConnectorManifest` is `extra="forbid"`, so a deployment that
puts `manifests-internal/` on the path anyway fails at startup with a message naming the file —

```
ConnectorError: .../manifests-internal/calc/connector.yaml: invalid manifest: 1 validation error
for ConnectorManifest / mount / Extra inputs are not permitted
```

— rather than serving a reduced surface. A **connector's** manifest carries no such key, precisely
because it would do the same thing to the deployments that are supposed to mount it.

Chemclaw3 keeps its `calc` bundle and its whole tool surface. What moves is the *computation*
underneath them, its durable jobs included: this server is called from inside
`science/calc/store.py::cached_compute`,
as a client, on a miss.

```python
hit = await store.get(key)  # the key is an argument — so it is needed *before* the compute
if hit is not None:
    return hit.result, True
result = await compute()
```

That signature is the thing that shapes the whole integration, and it is why this server serves a
tenth tool nobody in a conversation should call:

```
identity = await remote.calculation_key(tool, arguments)   # cheap: canonicalise, embed, hash
hit      = await store.get(identity.key)                   # the four fields, ready to use
if hit is None:
    payload = await remote.<tool>(**arguments)             # the SCF, only on a miss
    await store.put(StoredResult(key=identity.key, result=payload))
```

**Over which wire.** `calc` and `rxnlabel` serve every tool twice, as MCP on `/mcp` and as typed
HTTP/JSON on `POST /rpc/<tool>` (`chemclaw_contracts.rpc`; since `contract_version` 1.1.0), through
the same tool manager, so the two cannot answer differently
(`D-2026-10-14-backends-speak-typed-http-json-beside-mcp-for-one-release`). A backend caller has no
use for an MCP session: `/rpc` needs no handshake, and a pooled HTTP client keeps its connection.
The MCP surface stays for one release so Chemclaw3 can move behind a switch and move back.

One cheap round trip on a hit instead of a calculation; two calls on a miss, which is noise beside
minutes of CPU. The compute result carries the same `calc_key` string, so asserting it against
`identity.calc_key` is a free check that both sides agree.

Six `calc` tools have no computation to move at all, because they *are* the state — and they stay
exactly where they are, unaffected:

| Stays entirely in Chemclaw3 | What it is |
| --- | --- |
| `report_measurement`, `calculator_trust`, `calculator_outliers` | the calibration ledger — predictions reconciled against measurements |
| `find_calculations` | a query over the calculation cache |
| `list_artifacts`, `fetch_artifact` | the content-addressed artifact store |
| every `jobs:` entry | the Temporal workflows. Their *activities* now call this server's primitives; the orchestration, the retries and the durability stay put. |

### Composing a durable job out of primitives

The jobs' engines were re-cut rather than moved whole, because a composite's key names its own
output and cannot be looked up before it runs. Thermochemistry is the worked example:

```python
opt_key = await remote.calculation_key("relax_structure", {"structure": geometry})
relaxed = await cached(opt_key, lambda: remote.relax_structure(structure=geometry))
hess_key = await remote.calculation_key("compute_hessian", {"structure": relaxed["structure"]})
hessian = await cached(hess_key, lambda: remote.compute_hessian(structure=relaxed["structure"]))
thermo = rrho(hessian, relaxed["structure"], symmetry_number, temperature)  # local, pure Python
```

Both halves cache. That matters more than it looks: repeating `compute_thermochemistry` in Chemclaw3
today costs **0.007 s against 0.816 s** cold for ethanol and **0.012 s against 3.273 s** for ethyl
acetate — two orders of magnitude, entirely from the nested `xtb.opt`/`xtb.hess` entries. Shipping
the composite as one remote tool would have converted every repeat into a full recompute; composed,
every one of those hits still hits.

The same shape applies to the rest:

| Job | Composition |
| --- | --- |
| relaxed scan | `scan_point` per value — the sweep, the relative energies and the point cap are the caller's. The points were already independent: `run_scan` drives each from the input geometry rather than the previous one. |
| conformer ensemble | one `search_conformer_ensemble`, then Boltzmann populations and conformational entropy locally. |
| interaction energy | `embed_structure` ×2 → `relax_structure` ×2 → `combine_structures` → `search_binding_modes` → `relax_structure` on the best mode → subtract. Six cached rows instead of one, so changing the separation no longer re-relaxes both monomers. |
| reaction energetics / solvent screen | per-species `relax_structure` + `compute_hessian`, then stoichiometric sums. No new primitive was needed — it is composition all the way down. |

**`sample_conformers` and `compute_interaction_energy` are `expensive: true` in Chemclaw3's own
manifest, feeding `authz.expensive_actions`. That gate stays there** and is deliberately not
reproduced here: it is an authorization decision about a person, which a tool server has no basis to
make.

**The `crest` binary ships in this server's image**, which is what makes the sampling primitives —
and every Chemclaw3 composite over them — live rather than a documented intention. Chemclaw3's own
pods still have no `crest` and need none: the searches run here. A deployment that trims the binary
gets a refusal by name rather than a single-conformer answer wearing an ensemble's shape.

**One Chemclaw3 composite is built on them directly**: `microstate_pka` (the `predict_pka_ensemble`
job) is a conformer search of the neutral plus a `--deprotonate`/`--protonate` microstate search, so
the pKa it reports is a macrostate free-energy difference rather than one drawn microspecies. Both
halves are ordinary cached primitives here; the composition, the calibration and the warnings are
Chemclaw3's, exactly as the split requires.

**What the manifest here is for, then.** `servers/calc/connector.yaml` is this repository's own
declaration of the served surface — every tool classified, checked against the running server by
`tests/test_server.py`, and the thing a reviewer reads. It is not an instruction to register the
server as a Chemclaw3 connector, and `manifests-internal/calc/` exists because this repository
requires one registration per server rather than because Chemclaw3 should point at it.

**Never derive a key on the Chemclaw3 side.** `calc_version` is assembled from the installed
`tblite` and `rdkit` distribution versions, a Hamiltonian-revision constant, an `xtb --version`
subprocess and seven pKa calibration settings — none of which a Chemclaw3 pod has after the split.
The reconstruction does not fail loudly: `xtb_cli.binary_version()` returns the literal string
`"absent"` when the binary is missing, so the string comes out well-formed, matches zero rows in
`predictions`, and `calculator_trust("pka")` reports `UNCALIBRATED` — a confident answer about a
calibration that is merely unreachable. `calculation_key` exists so that nobody has to.

**One tool returns no key, and says why.** `predict_logd` never had one — Chemclaw3 did not cache
logD, because its expensive half is already a cached pKa, and the caveat names that pKa's key.

**The two CREST searches refuse to be keyed without their binary**, on purpose:
`CrestSpec.calc_version()` answers `crest-absent` rather than raising, so a key *is* derivable with
no crest and would name a program that cannot run. The probe refuses exactly where the search would.

### What the two repositories must still keep in step

Because Chemclaw3 never derives a key, the list is empty — and the one constant everybody expects to
be on it is not:

- **`CALCULATION_EPOCH`.** A source constant in both repositories, folded into every `params_hash`,
  bumped when a ChemClaw-side change makes an already-written row wrong.

  **The two compose; they are not compared, and the older claim that they "must match" rested on a
  premise that has since gone.** That premise was that Chemclaw3 still builds keys for its own
  in-tree calculators. It does not: `CalculationKey.build` has **no caller left** in its `src/`, and
  `cached_compute` has exactly one — `connectors/calc/remote.py::cached_remote`. Every row in
  `calculation_results` is now keyed by `remote_key`, which rebuilds this server's four fields and
  folds *its* epoch over **our** `params_hash`:
  `stable_hash({"epoch": <theirs>, "remote_params": <ours>})`. So a bump on either side alone
  changes the composed digest and misses every stored row, which is exactly what an epoch is for.

  Move them together anyway — it keeps the two epoch logs describing the same events — but as a
  convention, not as a correctness invariant, and knowing that a unilateral bump costs CPU rather
  than serving a stale row. `servers/calc/tests/test_key_contract.py` pins what a divergence would
  actually break: the pure `stable_hash`, the `{"epoch": ..., "params": ...}` envelope, the flat
  string format, and the four field *names* `remote_key` reads.

Three things that used to be on this list are **not**, and that is the point of `calculation_key`
rather than a happy accident:

- *The calculator settings.* `CHEMCLAW_PKA_*`, `CHEMCLAW_XTB_*` and `CHEMCLAW_SOLUBILITY_RMSE_LOG`
  are interpolated into version strings — but only this server reads them, so tuning a calibration
  here changes the version everywhere it appears, consistently, with nothing to keep in sync.
- *The RDKit build.* `structure_id` is a hash of an embedded geometry, and only this server embeds.
- *The flat key format.* `calculation_key` returns the four fields, so nothing parses the string.

### Checking it is really connected

```sh
curl -s localhost:8000/readyz             # connectors reported here
curl -s localhost:8000/metrics | grep chemclaw_connectors_unhealthy
```

Absence of an error is not success. Check one of these two.

## Deployment (OpenShift / Helm)

The step-by-step — apply, Secret, image, the Chemclaw3 values for each server — is
[`operations.md`](operations.md). What follows is why it is shaped that way.

On Chemclaw3's side, one value says the server is hosted elsewhere and gives the address:

```yaml
connectors:
  props:
    enabled: true
    server: true
    url: http://chemclaw-mcp-props:8850/mcp
```

Presence of `url` is the flag — there is no separate `external: true`, deliberately, because a
boolean and an address are two declarations of one fact that can disagree. That bundle then gets no
app Deployment and no Service from Chemclaw3's chart. `server: true` stays: it mirrors whether the
manifest declares an `endpoint:`, and the chart ignores a `url` beside `server: false`.

**A bare short name, in the same namespace.** Every NetworkPolicy the fleet chart renders
admits its caller with a bare `podSelector`, and a peer with a `podSelector` and no
`namespaceSelector` selects pods **in the policy's own namespace** — so a namespace-qualified address
resolves in DNS and is then dropped by the server's own ingress rule
(`D-2026-09-07-a-seam-that-stops-at-the-chart-is-not-a-seam` in Chemclaw3 records the same failure,
and is why its chart ships short names). Running the fleet in its own namespace is a change **here**
first — a `namespaceSelector` peer per policy — and then an address there; doing it in the other
order gets a connector that is configured, resolves, and times out.

On this side, each server ships:

- a rootless image built from `servers/<name>/Containerfile`, **built with
  `--build-arg CHEMCLAW_REVISION=$(git rev-parse HEAD)`** — see below;
- an entry in `deploy/helm/chemclaw-fleet/values.yaml`, rendered as a Deployment, Service,
  NetworkPolicy (default-deny egress, ingress from the Chemclaw3 pods and the Prometheus scraper
  only), HPA, PDB and ServiceMonitor;
- `MCP_ALLOWED_HOSTS` in the rendered Deployment, set to the server's own Service `name:port`
  (`chemclaw-mcp-props:8850`). `/mcp` sits behind upstream's DNS-rebinding guard, which admits a
  loopback `Host` only, so without it every call through the Service is a `421 Misdirected Request`
  — while `/healthz`, outside the MCP app, stays green and nothing else notices. **An address
  Chemclaw3 dials by any other name needs that name added here too**: an ingress host, a renamed
  Service, a port-forward to a non-loopback name. Entries are comma-separated `host:port` or
  `host:*`; a URL, a missing port or a wildcard host is refused at startup, naming the entry
  (`D-2026-10-02-the-rebinding-guard-stays-on-and-is-told-the-service-name`).

It also wires the bearer: the variable the manifest names as `auth.token_env`
(`CHEMCLAW_PROPS_TOKEN` for `props`), from a `secretKeyRef` into `chemclaw-secrets` with that
variable as the key — the Secret Chemclaw3's chart reads (`secrets.name`), in the same namespace, so
Chemclaw3 reads it to send and the server reads it to verify, one value. What the operator supplies
is the key in that Secret (`operations.md` §2); without it the pod does not start, which is louder
than a server that starts and refuses every `/mcp` call with 401 while `/healthz` stays green.

### The revision is a build argument, and forgetting it is silent

Chemclaw3's audit row records the *orchestrator's* commit. Since the chemistry moved here, the
process that computed a number ships on this repository's cadence instead, and that column no longer
names it. So `MCP_SERVER_REVISION` rides the `initialize()` handshake: `connector_app` stamps it onto
`serverInfo.version`, which every client already reads when it opens a session, and onto `/healthz`
for a probe that has no session. No extra endpoint, no extra round trip, no field on every result.

An image built without the build argument answers `"unknown"` rather than failing.
`tests/test_fleet_images.py` asserts the `ARG`/`ENV` pair in each Containerfile, and the Jenkins pipeline's
verify stage refuses an image whose `/healthz` does not report the revision it was built from — so a
hand-run build that drops the `--build-arg` is the remaining way to get `"unknown"`, and
`curl .../healthz` shows it.

### Which manifests reach the Chemclaw3 pod

Every fleet connector (`chem`, `safety`, `rxnpredict`, `props`, `thermalsafety`, `kinetics`,
`unitops`, `suitability`, `chembl`, `ocsr`, `pyexec`) arrives in the Chemclaw3 image through `chemclaw-contracts`,
pinned by commit in Chemclaw3's `pyproject.toml` until the release tag can be pushed. Nothing is
mounted, and mounting a fleet connector's name is refused. `manifests-internal/` is never a path to
add: it is the directory whose contents must not be discovered.

**`calc` and `rxnlabel` deploy like the rest and are registered like none of them.** Same images,
same NetworkPolicies, same bearer Secrets (`CHEMCLAW_CALC_TOKEN`, `CHEMCLAW_RXNLABEL_TOKEN`) — but
Chemclaw3 addresses the first from inside `cached_compute` (`CHEMCLAW_CALC_SERVER_URL`) and the
second from a background drain (`CHEMCLAW_RXNLABEL_SERVER_URL`), and their manifests must never
reach `CHEMCLAW_CONNECTORS_DIR`.

## Failure modes worth knowing

The operator-facing table — 421, 401, readiness 503s, session and admission refusals, egress
refusals — is in [`operations.md`](operations.md#5-troubleshoot). These are the ones specific to the
seam:

| Symptom | Cause |
| --- | --- |
| The agent answers a solvent question from memory, with no `source` | The connector is unreachable and degraded silently. Check `/readyz`. |
| Every MCP call returns 401 | The token env var is unset or differs between the two pods. It fails closed by design. |
| The server accepts connections then hangs on the first call | The MCP session manager is not running — the mount-does-not-run-a-lifespan trap. `connector_app` handles it; a hand-rolled transport does not. |
| `props` (or another opt-in connector) is bound on every turn although nothing enabled it | `CHEMCLAW_CONNECTORS_ENABLED` names it, or Chemclaw3 pins a `chemclaw-contracts` commit older than the manifest's `default_enabled: false`. Move the pin, or name the set in `CHEMCLAW_CONNECTORS_ENABLED`. |
| Startup error naming a connector | `CHEMCLAW_CONNECTORS_ENABLED` lists a name no bundle provides. That is deliberate: a typo must not silently remove a capability. For a fleet connector, the pinned `chemclaw-contracts` commit predates it; move the pin. |
| Chemclaw3 refuses to start with a connector name found in two directories | A fleet manifest was mounted beside the installed package's: a hand-copied `connector.yaml`, or a bundle listed in `extraConnectors.bundles` (the chart refuses the render too). Remove the mount; use `CHEMCLAW_CONNECTOR_URLS` to change an address. |
| Chemclaw3 refuses to start with `invalid manifest: ... mount ... Extra inputs are not permitted` | `manifests-internal/` is on `CHEMCLAW_CONNECTORS_DIR`. That is the guard working: those servers are addressed by configuration (`CHEMCLAW_CALC_SERVER_URL`, `CHEMCLAW_RXNLABEL_SERVER_URL`), never discovered. Remove the path. |
| Every calculation recomputes; the cache never hits | The key was derived locally instead of read from `calculation_key`, or a `CALCULATION_EPOCH` was bumped on either side (which invalidates every row deliberately — the two compose). The parts `store.get` needs come back from that tool ready to use; nothing on the Chemclaw3 side should be assembling one. |
| `calculator_trust("pka")` says `UNCALIBRATED` with n=0 on a calculator that has residuals | A `calc_version` was re-derived rather than read off the result. The ledger matches it exactly and does not pool versions, so a locally-built string — which comes out well-formed, because `binary_version()` answers `"absent"` rather than raising — matches nothing. |
| An xTB call takes minutes | Nothing is cached *on this server*. That is what `calculation_key` plus Chemclaw3's own store is for; a cold `optimize_geometry` on a drug-sized molecule is tens of seconds to minutes and a `compute_hessian` is 6N single points, and the manifest allows 900 s. |
| A `calc` call is abandoned by Chemclaw3 while this pod keeps computing | Chemclaw3's `CHEMCLAW_CALC_*_TIMEOUT_SECONDS` was lowered, or this server's budget raised, past the 120 s margin between them. See `servers/calc/README.md`, "Cost". |
| `connector-validate` fails on `auth` | A non-loopback URL with `mode: none`. Declare bearer. |
