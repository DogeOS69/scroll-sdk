# scroll-monitor

Self-contained observability stack for Scroll SDK. The default profile installs
Grafana, Prometheus/Alertmanager, Loki, and Grafana Alloy in one namespace.

## Architecture

```text
Scroll services -- ServiceMonitor --> Prometheus ----> Grafana --> Slack / Email
                                  \--> Alertmanager (infrastructure rules)
Pod logs -------- Grafana Alloy --> Loki ------------> Grafana
OTLP clients ---- Grafana Alloy --> Prometheus
```

The chart vendors the following dependencies:

| Dependency | Version | Default |
| --- | --- | --- |
| Grafana (grafana-community) | 14.4.0 | enabled |
| Loki | 7.5.0 | enabled |
| kube-prometheus-stack | 93.1.0 | enabled |
| Grafana Alloy | 1.15.0 | enabled |

Helm installs CRDs only when a release is first installed. Before upgrading an
existing release to a chart with a newer kube-prometheus-stack, apply the
chart's CRDs; `make install-scroll-monitor` in `examples/` does this on every
run. Render them with the release's values and keep the files from `crds/`
directories (the Makefile's `CHART_CRDS` filter):

```shell
helm template scroll-monitor ./charts/scroll-monitor --include-crds --values <release values> \
  | <CHART_CRDS filter> | kubectl apply --server-side --force-conflicts -f -
```

Do not use `helm show crds` here. It ignores subchart conditions
([helm/helm#8508](https://github.com/helm/helm/issues/8508)) and also lists the
disabled Loki `grafana-agent-operator` copies of `podlogs`, `podmonitors`,
`probes` and `servicemonitors`. Those are older than the copies from Alloy and
kube-prometheus-stack, and applying the stream installs whichever copy comes last.

Promtail is not supported. Log and OTLP collection is provided by Grafana Alloy
directly through the official Alloy chart dependency.

## Standalone installation

```shell
helm upgrade --install scroll-monitor ./charts/scroll-monitor \
  --namespace monitoring \
  --create-namespace
```

The default service endpoints assume every component is in the same namespace.
They are configurable under `monitoring.datasources` and
`alloy`.

## Instatus status page

Prometheus supplies core and probe facts to the chart's Python health evaluator.
One process owns evaluation, confirmation windows and durable Instatus delivery;
Grafana consumes metrics for visualization and internal alerts. Runtime policy lives
in `scripts/status_page_health.py`, not in CLI-generated PromQL. Runtime credentials
are scoped component/heartbeat webhooks; no Instatus management API key is needed.

Each tick evaluates every rule at one instant `queryLagSeconds` (default 15) in the
past. A query at wall-clock "now" can read a scrape that Prometheus has not finished
committing, and the evaluator then reports a fully observed component as `unknown`
for that tick (seen as a `StatusEvidenceIncomplete` flap every few minutes on
`public-rpc`). Detection and recovery are therefore 15 seconds later than the
configured `failureFor` and `recoveryFor`.

Production profiles keep status-page automation disabled until configured. When
enabled, components default to automatic, requiring reviewed inputs and bindings.
CLI emits deployment parameters and exact cleanup of previous managed Grafana
public publishers. See the two-stage migration in the architecture guide.
See the [configuration and Secret inventory](../../examples/scroll-monitor-configuration.md#instatus-native-webhook-configuration)
and [architecture](../../docs/status-page-architecture.md).

The evaluator's container resources are configurable through
`statusPage.publication.delivery.resources`. Defaults request `100m` CPU and
`64Mi` memory, with limits of `1000m` CPU and `256Mi` memory. The CPU limit allows
short concurrent query bursts even when average usage is low. Sizing changes do
not require regenerating status-page bindings. Resource changes
recreate the single delivery Pod; its existing PVC retains the delivery journal.

The delivery journal (`delivery.sqlite3` on the `<release>-status-delivery` PVC)
is the only record of the incidents this chart has opened on Instatus. The
evaluator sends `resolved` only for an incident recorded as active in its own
journal; it has no Instatus management API access and cannot discover incidents
opened by another instance. Deleting the PVC, or changing `statusPage.environment`,
`chainId` or the page binding (the evaluator refuses to reuse a journal bound to a
different identity, so the PVC has to be recreated), therefore orphans every
incident that is still open: the new instance reports every component
`operational` while the public page keeps showing the old disruption. Before a
cutover or a planned PVC rebuild, place the components in a maintenance window so
the retiring instance opens nothing; after the rebuild, resolve the previous
instance's open incidents by hand in the Instatus dashboard (Incidents > Add an
update > Resolved, components back to Operational). Automatic reconciliation is
deliberately not attempted: a blind `resolved` would also close incidents a human
opened on purpose, and after an identity change the alert fingerprint no longer
matches the old incidents anyway.

## Dashboard and alert assets

Dashboard ConfigMaps are controlled by `dashboards.bundled.enabled` and are
rendered independently of `grafana.enabled`, allowing an external Grafana
sidecar to discover them.

Application alerts are **Grafana-managed**. The original business, funding,
progress, and log rules are enabled by default. The extended service diagnostic
catalog is **enabled by default**. A Helm
post-install/post-upgrade Job seeds the rules into **Scroll Monitor Alerts**
using the HTTP API with `X-Disable-Provenance: true`. You can edit and
pause/resume them directly in **Alerting > Alert rules**, without making copies.
This follows Grafana's [editable API provisioning](https://grafana.com/docs/grafana/latest/alerting/set-up/provision-alerting-resources/http-api-provisioning/).
The Job adds missing bundled rules and preserves existing expressions, labels,
notification settings, evaluation intervals, and pause state on upgrades. UI
changes and contact points are stored on the Grafana PVC. Deleting a bundled
rule causes it to be recreated on the next upgrade; pause it to keep it disabled.
Changes to bundled defaults apply to new rules; existing rules remain UI-owned.
Known shipped query defects can carry an exact-expression migration. These
migrate only matching managed rules; customized queries remain untouched.

### Workload and resource alert policy (enabled by default)

The chart supplies 37 active workload/resource rules in three configuration sections,
independently of the paused service diagnostic catalog. They use `alert_scope` for
routing and `alert_category` for classification. These are starting thresholds for
this deployment, not universal SLOs; tune them against workload baselines and the
time needed to recover or expand capacity.

| Category | Warning | Critical |
| --- | --- | --- |
| `pod-health` | Any observed restart/abnormal exit/failed non-Job pod; three restarts in 10m; crash-loop evidence with continuously unready pod for 5m; other unready pods for 10m | Controller availability rules below |
| `availability` | Deployment, StatefulSet or DaemonSet has some ready replicas but fewer than desired for 10m | Desired replicas >0 and no available/ready replicas for 2m |
| `job-health` | Job condition Failed=true, without an extra pending period | Classify business-critical job outcomes separately |
| `disk-capacity` | Kubelet filesystem usage >=85% for 30m; other node filesystem or PVC usage >=80% for 5m; or predicted exhaustion in 4–24h for 30m | Kubelet filesystem usage >=88% for 5m; other node filesystem or PVC usage >=95% for 5m; or predicted exhaustion in <4h for 5m |
| `disk-inodes` | Inodes >=90% used for 5m | Inodes >=95% used for 5m |
| `disk-health` | — | Persistent node filesystem read-only for 2m |
| `memory` | Node unavailable memory >=90%, container working set/limit >=85%, for 10m | Either ratio >=95% for 5m |
| `cpu` | Node or container CPU >=90%, or container throttled periods >=25%, for 15m | Use service availability, latency and backlog to identify urgent impact |
| `node-pressure` | — | Kubernetes MemoryPressure or DiskPressure for 2m |

Warning and critical bands for the same utilization/forecast metric are mutually
exclusive. A transition starts the new severity's pending period. The kubelet
filesystem usage warning is the exception: it keeps firing above the critical
threshold, so usage that moves back and forth across the critical threshold
does not restart the warning's 30m pending period. Above the critical threshold
both alerts are active and each sends its own notification. Capacity and
forecast checks can both fire; notification grouping combines their symptoms.
Pod failures and memory/CPU pressure can also be related; grouping does not infer
root cause or inhibit alerts across different categories.

#### Scope and prerequisites

- `businessPodAlerts`: Running-Pod readiness, crash loops, Deployment/StatefulSet
  availability and terminal Job failures are checked throughout the cluster.
  Pod restart/failure events, including init containers, retain the release
  namespace and `podNameRegex` / `excludePodNameRegex` selectors. DaemonSet checks
  retain the release namespace and `workloadNameRegex`. Desired replicas of zero
  are excluded. Jobs are excluded from individual pod-failure rules; their
  terminal Failed condition is monitored instead of failed attempts. Pod
  readiness checks exclude terminating pods. Disruptive controller rollouts may
  still cause availability alerts; use an appropriate maintenance mute.
- `diskAlerts`: Node filesystems and PVCs throughout the collected cluster.
  Node mount points matching `kubeletMountpointRegex` (`/`, `/var`,
  `/var/lib/kubelet` and `/var/lib/containerd` by default) hold kubelet or
  container runtime data, and their thresholds follow the kubelet's own cleanup.
  Remove `/` from the pattern when that data lives on a separate filesystem.
  With default kubelet settings, image garbage collection runs from 85% usage
  down to 80%, so such a filesystem commonly sits near 80% and that alone is not
  actionable. `NodeDiskUsageHigh` fires when usage stays at or above
  `nodeUsagePercent` (85) for `nodeWarningFor` (30m), meaning garbage collection
  could not reclaim enough. `NodeDiskUsageHighCritical` uses
  `nodeCriticalUsagePercent` (88), which must stay below
  `100 - kubeletEvictionAvailablePercent`, the usage at which the kubelet starts
  evicting pods; the chart rejects values that break this. Leave enough
  margin for the disk to keep filling during `nodeCriticalFor`. Set
  `kubeletEvictionAvailablePercent` to the highest `evictionHard`
  available-space percentage for these filesystems: `nodefs.available`, and
  also `imagefs.available` when images share the filesystem. The default of 10
  matches node images that set only `nodefs.available=10%`. The upstream kubelet
  defaults, used for example by kubeadm and GKE, also set
  `imagefs.available=15%`, which starts eviction at 85% usage together with
  image garbage collection, leaving no room for an alert in between. There, set
  15, lower the kubelet's `imageGCHighThresholdPercent` and
  `imageGCLowThresholdPercent` (for example to 75 and 70), and set both node
  thresholds between the new garbage collection threshold and 85 (for example
  80 and 83). Lowering only the alert thresholds puts the warning inside the
  normal garbage collection range, where it fires on healthy nodes. Change these
  settings whenever the kubelet's `imageGCHighThresholdPercent` or
  `evictionHard` change. Other node
  filesystems (`NodeDataDiskUsageHigh`) and PVCs have no kubelet cleanup and use
  `usagePercent` (80) and `criticalUsagePercent` (95).
  Upgrading from 0.1.64-dogeos or earlier: `usagePercent`, `criticalUsagePercent`,
  `warningFor` and `criticalFor` no longer apply to the kubelet mount points.
  Move any override meant for those filesystems to the `node*` settings.
  Grafana rules that still hold the shipped 0.1.64-dogeos queries migrate on
  the next seed. A `NodeDiskUsageHigh` or `NodeDiskUsageHighCritical` query edited
  in Grafana is kept as is; it still covers every node mount, so data disks then
  alert both there and in the new `NodeDataDisk*` rules. Narrow the edited
  query or pause the new rule.
  `excludeMountpointRegex` excludes intentionally read-only or unmanaged node
  mounts; it does not filter PVCs. Memory/pseudo filesystems and zero capacities
  are excluded. Read-only filesystems use their own fault rule.
- `resourceAlerts`: Node memory, CPU, pressure and container CPU throttling
  throughout the collected cluster. Container CPU/memory utilization retains
  the release namespace and pod selectors above. Utilization ratios cover
  regular application/sidecar containers with positive limits; absent/zero limits
  are excluded. Init-container failure remains covered by pod-health rules, but
  init-container limit ratios are not included.

Node metrics require node-exporter, container utilization requires kubelet cAdvisor,
and workload/limit/pressure metrics require kube-state-metrics. The bundled stack
collects these by default. These rules do not depend on kube-prometheus recording
rules, so Grafana and Prometheus fallback use the same expressions.

Node memory uses `1 - MemAvailable / MemTotal`, allowing for reclaimable cache.
Container memory uses working set divided by **that container's limit**, not its
request and not the node's total memory. This is a headroom heuristic, not an exact
OOM predictor; recent OOM exits are additionally covered by pod-health rules.
Container CPU uses a five-minute CPU rate divided by its CPU limit. CPU throttling
is the fraction of scheduling periods with throttling, not percent CPU time lost.
High CPU alone is warning-level, since batch/proof/sync work can legitimately
saturate CPU. Scrape replicas are deduplicated before container/limit joins.

Node disk usage is `100 * (size - available) / size`, including reserved space
unavailable to applications. PVC usage is `100 * used / capacity`. Compute each
kubelet ratio before taking the maximum per PVC to avoid double-counting mounts.
Forecasts use current available bytes divided by the negative six-hour slope;
they require declining free space, <40% available, a sample six hours ago, at
least 60 samples in the window, and unchanged capacity throughout that window.
Expansion suppresses forecasts until a stable history returns. Static capacity
alerts clear as soon as the reported ratio falls below the threshold.

PVC capacity/inode/forecast coverage requires mounted filesystem volumes and a
storage driver exposing the respective kubelet volume statistics. Raw block
volumes, unmounted disks and unsupported metrics need storage-specific collectors.
Missing metrics do not mean healthy storage and do not fire capacity rules; retain
collector/target-health monitoring. External dstack GPU hosts retain their own
optional host rules and configured thresholds.

Single observed restarts/abnormal exits remain warning notifications even after
recovery, with a ten-minute observation window. Successful process exits followed
by a restart count as restarts. Crash-loop alerts also require current unready
status for the pending period, so a recovered pod does not trigger a delayed
crash-loop alert just because a historical event remains in the lookback window.
These are incident alerts, not a durable event stream: scrapes may miss very short
lived pods and multiple failures may be grouped into one incident.

#### Grafana Slack routing

Both production profiles set `businessPodAlerts.contactPoint`,
`diskAlerts.contactPoint` and `resourceAlerts.contactPoint` to `slack-alerts`.
The seed Job creates the configured empty `slack-alerts` destination by default;
add its Slack integration and webhook in the Grafana UI when ready. Other named
Slack contacts must already exist. Webhook credentials are not stored in values.

The seed Job adds three narrowly scoped notification-policy branches, matching
`managed_by=scroll-monitor` and a folder/scope-specific `scroll_monitor_route`
label attached only to these new rules. It reads and preserves the existing root
and all unrelated branches; previously created branches and UI edits are preserved
on later upgrades. The seeder account needs notification-policy read/write access.
Grafana 11 per-rule notification settings require grouping by alert name, so these
rules use policy routing to group by category, severity and resource identity. For example, restart and abnormal-exit symptoms for the same pod
UID share a group. Different PVCs, workloads and container resources remain
separate. Warnings wait 30s to collect related symptoms; critical groups add no
initial grouping delay. Group updates are spaced 5m apart and ongoing incidents
repeat every 4h. Severity is part of the group key so a critical incident does not
wait behind a warning's group interval. The shared Slack template displays all
included alert summaries and their resource labels.

Actual detection also waits for scraping and rule evaluation (normally 1m), plus
the pending period above. Existing Grafana routing, labels and pause state remain
UI-owned on upgrades; existing rules need their category/severity/routing updated
in the UI if created with a previous policy. Rules with an older direct contact
need to switch to policy routing and carry the matching `scroll_monitor_route`
label to use the new grouped policy. Untouched chart-managed expressions
and pending periods reconcile using the seeder's stored baseline. An empty contact
point (chart defaults) inherits Grafana policies. These scoped routes are independent
of the infrastructure Alertmanager's default null receiver. With Grafana alerting
disabled, configure Prometheus/Alertmanager notification receivers separately.
If both systems notify overlapping infrastructure alerts, choose one notification
owner or configure appropriate suppression to avoid duplicate incidents.

Offline tests verify expression behavior and routing configuration, not live Slack
delivery. Validate delivery in the deployed Grafana; mutes and contact failures
still apply. No automatic escalation from warning to a paging system is implied
by a severity label alone.

References: [node-exporter defaults](https://github.com/prometheus/node_exporter/blob/master/docs/node-mixin/config.libsonnet),
[Kubernetes resource limits](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/),
[Job metrics](https://github.com/kubernetes/kube-state-metrics/blob/main/docs/metrics/workload/job-metrics.md).

### Extended service diagnostics (enabled by default)

`serviceAlerts.enabled: true` includes 91 additional rules for
withdrawal-processor, tso-service, proof-coordinator, l2-reth nodes, l1-interface,
eth-da-submitter, cubesigner-signer, and fee-oracle. `serviceAlerts.paused: false`
is the default: new Grafana rules start active and the Prometheus backend
includes the catalog. Existing explicit per-rule pause overrides remain effective.

For an existing Grafana installation, changing the default does not overwrite
saved UI pause states. Resume those rules explicitly or configure per-rule
`grafanaAlerting.pauseRules` overrides. On Prometheus, remove or set false any
legacy per-rule pause overrides when enabling this catalog. Setting
`serviceAlerts.paused: true` explicitly still omits the whole catalog there.

See [the service alert review](SERVICE_ALERT_REVIEW.md) for source requirements,
thresholds and the historical implementation review. Validate metric availability
against the running images; missing series do not establish healthy operation.
Service metrics belong in the application repositories, while this chart owns
alert expressions and their behavior tests.

The Job uses the Grafana admin Secret (including `grafana.admin.existingSecret`).
Its credentials must match the running Grafana database; changing the Helm
admin password does not reset a password already stored in Grafana. Alternatively,
set `grafanaAlerting.authSecret` to a Secret containing a `token` for a Grafana
service account with permission to create folders and manage alert rules in
organization 1. Use `grafanaAlerting.url` for a custom service URL or subpath.

`grafanaAlerting.enabled: false` restores native Prometheus application rules
when `prometheusRules.enabled` is true. Native rules are also used when bundled
Grafana is disabled. Only one application-rule backend is rendered at a time.
Switching away from Grafana does not delete rules stored in its database: pause
or remove them in the UI before switching to avoid duplicate evaluation.
Kubernetes rules and `kube-prometheus-stack.additionalPrometheusRules` continue
to use Prometheus/Alertmanager and are not editable Grafana rules.

### Slack channels and email recipients

1. Sign in to Grafana as an administrator, open **Alerting > Contact points**,
   and select the built-in **Grafana** Alertmanager.
2. Edit the bootstrapped `slack-alerts` contact point. Add a **Slack** integration
   with a webhook URL for the desired channel, or a Slack bot token and channel
   recipient. Add integrations for additional channels as needed.
3. Optionally add an **Email** integration to the same contact point. Enter the recipient
   list separated by semicolons or newlines. Slack and email can receive the same
   alert. Use **Test** for each integration and save the contact point.
4. In **Alerting > Notification policies**, verify the default selects
   `slack-alerts`. Existing custom defaults are preserved. If using a different
   contact point, select it in the default or a matching child policy.

By default, `grafanaAlerting.defaultContactPoint` enables a UI-editable empty
contact point named `slack-alerts`. The existing seeder creates it before scoped
notification policies and rules, and switches only Grafana's built-in default
receiver to it: `grafana-default-email` before Grafana 13, or the empty `empty`
receiver in Grafana 13. Grafana 13 removed the full Alertmanager configuration
write, so there the seeder uses Grafana's receivers API, which keeps existing
integration secrets and rejects writes that race a UI edit. Add a Slack integration/webhook to
`slack-alerts` in the UI to start delivery. Until then this destination sends
nothing; rules still evaluate. Set `defaultContactPoint.enabled: false` to opt out,
or configure `defaultContactPoint.name` for a different destination name.

On each install or upgrade, the seeder binds blank Slack Title and Text Body
fields in `defaultContactPoint.name` to `scroll-monitor.slack.title` and
`scroll-monitor.slack.text`. After adding a Slack integration in the UI, run
another chart upgrade to bind it, or enter these template calls in the UI:
`{{ template "scroll-monitor.slack.title" . }}` and
`{{ template "scroll-monitor.slack.text" . }}`. This is an install/upgrade hook,
not a continuous watcher of UI changes. Set
`grafanaAlerting.notificationTemplate.bindDefaultContactPoint: false` to opt out
of new bindings; this does not remove existing bindings. Disabling the shared
notification template also disables automatic binding.

Custom nonblank Title/Text Body fields, webhook secrets, other integrations,
custom default receivers and child policies are preserved. Untouched chart
templates follow chart upgrades; UI-edited templates are preserved. A custom default is
never replaced automatically; change it explicitly in Notification policies if
needed. The bootstrap uses the Grafana UI configuration API, which supports empty
receivers and requires organization-admin access, with the seeder's existing
credentials. File-provisioned resources remain subject to Grafana's ownership
guards. The optional Instatus contact point is independent and is not made the
default. External Prometheus Alertmanager receivers are not copied to Grafana.

Grafana OSS needs an SMTP transport before it can send email. Configure the
transport once at deployment time; manage recipient lists in the UI afterward:

```yaml
grafana:
  smtp:
    existingSecret: grafana-smtp # Existing Secret with keys user and password
  grafana.ini:
    smtp:
      enabled: true
      host: smtp.example.com:587
      from_address: alerts@example.com
      from_name: Scroll Monitor
      startTLS_policy: MandatoryStartTLS
```

Store SMTP credentials in the referenced Kubernetes Secret. Slack credentials
are entered in the Grafana contact point. See the official
[Slack](https://grafana.com/docs/grafana/latest/alerting/configure-notifications/manage-contact-points/integrations/configure-slack/)
and [email](https://grafana.com/docs/grafana/latest/alerting/configure-notifications/manage-contact-points/integrations/configure-email/)
integration documentation. The production values include commented SMTP fields.

### Retired rules

The old six fixed-address `ether_balance_of_*` rules have been removed from both
production profiles: `balance-checker` is no longer deployed, and two of their
thresholds were `< 0`. See [the business alert review](ALERTING_REVIEW.md) for
the rules and source references for the current DogeOS workflow.

### Business and funding alerts

`WFBuildQueueStalled` uses the current-head job age metric from
[dogeos-core #1529](https://github.com/DogeOS69/dogeos-core/pull/1529):
`withdrawal_processor_protocol_job_head_oldest_age_seconds`. A current job in
`queued`, `building`, `built`, `failed_retryable`, or `bug` must be older than
30 minutes for another 10 minutes before the critical alert fires. Core excludes
superseded historical jobs from this metric; current bugs remain actionable.
The observation must have a valid `job_head` snapshot, a nonfuture timestamp
less than 120 seconds old, and a successful scrape.

During rolling upgrades, each namespace/job/instance still exposing only the
old metrics falls back to `withdrawal_processor_protocol_job_oldest_age_seconds`
with its `jobs` snapshot guard. Such instances can still alert on historical
failures until WP is upgraded. Any head-aware age, validity, or timestamp series
disables that fallback for its target, including when the new snapshot is
invalid. The old metric remains available for historical dashboards.

The separate `WPProtocolObservationUnavailable` warning (under `businessAlerts`)
already covers the new `source="job_head"`: an invalid or stale snapshot lasting
five minutes alerts there instead of treating cached ages as current evidence.
Keep both `businessAlerts` and `serviceAlerts` enabled for this coverage. A queue
alert disappearing because its observation became unavailable does not establish
recovery. Exact shipped Grafana expressions are migrated while preserving
operator overrides, including pause state and notification settings.

`WFLaneTransactionUnconfirmed` uses
`withdrawal_processor_wf_unconfirmed_oldest_age_seconds`: the age of the oldest
broadcast WF lane transaction that is not yet in a Dogecoin block, or 0 when
there is none. It fires when that age stays above 900 seconds (about 15 blocks)
for another 5 minutes. Like the other withdrawal-processor age rules, it requires
a valid snapshot source `wf_unconfirmed` no older than 120 seconds from a scraped
target. When the withdrawal processor cannot read its ledger or the Dogecoin
mempool, the gauge keeps its last value and the source becomes invalid: this rule
stays silent and `WPProtocolObservationUnavailable` reports the unavailable
observation instead. A withdrawal processor build that does not export the
`wf_unconfirmed` source leaves the rule silent.

`TSONoRegisteredSigners` and `FeeOracleStale` require an observed signer count
or computation timestamp. Missing metrics instead trigger the warning rules
`TSOSignerMetricMissing` and `FeeOracleMetricMissing` after five minutes. This
distinguishes a missing scrape target or undeployed service from an observed
business failure. Missing telemetry remains actionable and is not replaced by
zero. If fee-oracle is intentionally absent, pause its rules in Grafana.

Upgrading from the previous bundled queries removes their `or absent(...)`
branches only when the stable UID, managed label, datasource UID and exact old
expression match. The seeder also corrects the old description if it is still
unchanged. Pause state, notification settings, group interval, custom
annotations and other operator settings survive. Migration metadata is omitted
from native Prometheus rules.

`DogecoinWalletUnspentEntriesHigh` (warning, 30m) watches
`indexer_dogecoin_wallet_unspent_entries`, the size of the last `listunspent`
reconciliation listing per watched address. The indexer reads that listing within
a 1 GiB limit, roughly 3M entries; past it, reconciliation of the address stops
working. Anyone can grow the listing by dusting the address, so the rule fires
above one million entries, about a third of the limit. Older images do not export
the gauge.

`DogecoinIndexerLag` now alerts when `indexer_dogecoin_last_synced_block`
remains unchanged for two minutes, separately for each namespace, job and instance.
The default `dogecoinIndexerAlerts.jobRegex` selects `l1-interface` and
`withdrawal-processor`; change it if the deployment uses different job names.
No node-tip metric or confirmation configuration is needed. The rule observes
changes to the confirmed processed height, so a confirmation-policy change or
lack of new Dogecoin blocks can also leave it unchanged and trigger the rule.

The query requires two minutes of history, multiple samples in the window, and
a currently present series. It compares the window's left boundary as well as
changes within the window to avoid firing early after a recent height update.
Missing metrics do not count as a stall. Any observed height change, including
a decrease, resets this unchanged-value condition. The rolling window already
provides the two-minute delay, so `for` is `0s`; the one-minute evaluation
interval determines when the condition is next checked.

The name is retained to preserve the existing Grafana UID. Both the original
raw-gap query and the shipped confirmation-adjusted query have exact migrations;
unchanged descriptions and the old default `for: 10m` migrate with them.
Operator-edited queries, pending periods, pause state and notification settings
are preserved. Retain old `confirmationsByJob` / `maxExcessLagBlocks` values during
an upgrade if they were customized: they only reconstruct the old query for
migration and do not affect the new rule. If they are no longer available or the
saved query was edited, update the existing Grafana rule explicitly.

`businessAlerts.enabled` installs the accepted safety, proof-work, WF job,
replay/reorg recovery, signer, TSO progress, and DA publication alerts. The
canonicality observation counter has its own warning rule and is no longer
included in the generic DA failure counter. Time thresholds are configurable
under `businessAlerts`; see [the alert review](ALERTING_REVIEW.md) for the
underlying failure modes.

Newer eth-da-submitter images wait out Ethereum fee spikes: while fees are a set
multiple above their 24-hour median, publication defers with policy reason
`fee_above_normal` until the oldest ready batch reaches that tier's `max_wait`
(`[publish].fee_spike_tiers`, by default 2, 4 or 6 hours), then publishes anyway.
`EthDAPublishBacklogStalled` does not fire for such a wait. A backlog older than
`feeSpikeMaxWaitSeconds` (default 21600, the longest default `max_wait`) fires
whatever the reason, so keep that timing parameter at the longest configured
`max_wait`. `EthDAPublicationFeeBlocked` already counts only the hard fee caps,
which have no time limit.

TSO runtime alerts use the current exported states `proposed`,
`collecting_signatures`, and `collecting_p2pkh`. They detect pending signing work
without completed signing cycles and recurring dispatch failures, timeouts, or
rejections. For exact role-count checks, populate
`businessAlerts.requiredSignersByRole` from the active bridge policy, for example
`{Correctness: 2, Attestation: 3}` only if those are the actual requirements.
There is no universal quorum threshold, so the map defaults to empty. Role names
are case-sensitive and must match `tso_core_registered_signers_by_role`.

Funding alerts are controlled by `balanceMonitoring.enabled`:

| Account | Source | Default low-balance threshold |
| --- | --- | --- |
| Dogecoin fee wallet | `fee_wallet_total_unredeemed_utxo_amount / 1e8`, scoped to the WP job | Less than 100 DOGE; configurable initial threshold |
| Fee oracle | `eth_getBalance` through the service's L2 RPC | Less than 5 native units, expressed as ETH / 1e18 wei |
| Ethereum DA submitter | `eth_getBalance` through the Ethereum RPC | Less than 0.1 ETH |

The fee-wallet gauge already exists in dogeos-core and the bundled dashboards.
The embedded Dogecoin indexer sums canonical, non-orphaned UTXOs with
`redeemed=false`, in satoshis, after successful block processing. Newer images
count only outputs paying the configured fee-wallet address; coins left on a
retired fee wallet are reported in `fee_wallet_other_script_unredeemed_utxo_amount`
and do not count toward the threshold. It does **not**
deduct WP reservations or certify immediate spendability. The low-balance rule
uses this existing inventory metric. Indexer health/lag and the missing-balance
rule help identify observation failures. Configure `minimumDoge` to the desired
funding reserve.

The bundled account-balance exporter performs only `eth_chainId` and
`eth_getBalance(address, "latest")` calls. It polls every 60 seconds and exposes
Prometheus metrics through its ServiceMonitor. It needs public addresses and RPC
endpoints, with no signing keys or KMS access. Fee oracle must use the L2 chain
where its oracle update transactions are sent; the DA submitter must use the
Ethereum network where it publishes blobs. An optional expected chain ID rejects
observations from the wrong network.

Configuration generators should populate these fields in production values:

The matching `scroll-sdk-cli` `setup prep-charts` command generates this block
from the real service signers in doge-config. It takes the fee-oracle RPC and
chain ID from `config.toml` `general.L2_RPC_ENDPOINT` / `general.CHAIN_ID_L2`,
and the DA RPC and chain ID from doge-config `ethereumDa.submitterRpcUrl` /
`ethereumDa.chainId`. KMS expected addresses must match the canonical account
addresses. Repeated generation refreshes these deployment facts and preserves
operator thresholds. An explicit empty `rpcUrl` with `exporter.envFromSecret`
set remains Secret-owned; addresses and expected chain IDs remain generated.

```yaml
balanceMonitoring:
  enabled: true
  feeWallet:
    minimumDoge: 100
  ethereum:
    feeOracle:
      address: "<FEE_ORACLE_PUBLIC_ADDRESS>"
      rpcUrl: http://l2-rpc:8545
      expectedChainId: "<L2_CHAIN_ID>"
      minimumEth: 5
    ethDaSubmitter:
      address: "<ETH_DA_SUBMITTER_PUBLIC_ADDRESS>"
      rpcUrl: "<ETHEREUM_RPC_URL>"
      expectedChainId: "<ETHEREUM_CHAIN_ID>"
      minimumEth: 0.1
```

The chart maps these fields to the following exporter environment variables:

| Values path under `balanceMonitoring.ethereum` | Environment variable |
| --- | --- |
| `feeOracle.address` | `SCROLL_BALANCE_FEE_ORACLE_ADDRESS` |
| `feeOracle.rpcUrl` | `SCROLL_BALANCE_FEE_ORACLE_RPC_URL` |
| `feeOracle.expectedChainId` | `SCROLL_BALANCE_FEE_ORACLE_EXPECTED_CHAIN_ID` |
| `ethDaSubmitter.address` | `SCROLL_BALANCE_ETH_DA_SUBMITTER_ADDRESS` |
| `ethDaSubmitter.rpcUrl` | `SCROLL_BALANCE_ETH_DA_SUBMITTER_RPC_URL` |
| `ethDaSubmitter.expectedChainId` | `SCROLL_BALANCE_ETH_DA_SUBMITTER_EXPECTED_CHAIN_ID` |

For credentialed RPC URLs, set `balanceMonitoring.exporter.envFromSecret` to an
existing Secret containing these environment-variable keys, and leave the
corresponding values fields empty. Explicit nonempty values take precedence over
the Secret. Restart the exporter after changing a Secret; values changes update
the Deployment automatically. Expected chain IDs accept decimal or `0x` hex.

Missing or invalid addresses/RPCs are reported as collection failures. Failed
collections omit the balance sample, retain the last-success timestamp, and
expose a bounded error reason. They never convert an RPC failure to a zero
balance. Separate alerts detect failed/stale collection and missing monitoring
for either account. The production examples use `<TODO>` address, L2 RPC and
chain-ID placeholders; the generator must replace them before deployment.
Their Sepolia RPC is the user-selected `https://ethereum-sepolia-rpc.publicnode.com`;
the generator must still select the endpoint for the deployment's actual network.

Inspect `scroll_account_balance_collection_status{reason!="none"}` when collection
fails. HTTP 401/403 maps to `rpc_access_denied`, HTTP 429 to `rpc_rate_limited`,
and other HTTP failures to `rpc_http_error`. Transport failures remain
`rpc_unavailable`; JSON-RPC errors use `rpc_error`. Provider response bodies and
credentialed URLs are never exposed in these labels. Increasing the timeout
cannot repair an access denial; configure an RPC endpoint that allows the
exporter's read requests from the deployment network.
The exporter sends `User-Agent: scroll-monitor-account-balances/0.1` to identify
itself. The read-only investigation reproduced Cloudflare 403 / 1010 for Python's
generic User-Agent at both tested public RPCs; the explicit exporter identity
allowed the reads. Switching RPC URLs alone did not repair the generic client.

Low-balance rules have no pending period: they fire on the next one-minute rule
evaluation after a low balance is observed. Notification delivery also follows
the configured notification policy. Helm threshold values initialize new
Grafana rules; existing rules remain editable in Grafana and retain their saved
thresholds on upgrade. For the native Prometheus fallback, Helm updates thresholds
directly. Disable only `balanceMonitoring.exporter.enabled` when another exporter
already supplies the same account metrics and labels.

### Progress alerts

| Rule | Dashboard metric | Coverage |
| --- | --- | --- |
| `ProtocolStateWFTxNumberStalled` | Protocol State WF Tx Number | l1-interface and withdrawal-processor |
| `ReplayHeadWFTxNumberStalled` | Replay Head WF Tx Number | withdrawal-processor |
| `L2BatchHeightStalled` | L2 Batch Height — no increase for `businessAlerts.l2BatchStallSeconds` (default 7200 seconds / two hours) while a published batch waits; shared with Withdrawals health | l1-interface and withdrawal-processor |

These critical alerts fire when the gauge has no positive step in a rolling
window, sampled every minute. They evaluate independently per `namespace` and
`job`, using the maximum across replicas of each service. Decreases are not
progress, and resumed growth clears the condition at the next evaluation. A full
window of history and a currently present series are required; there is no
additional pending window. Missing metrics are not classified as stalled progress;
existing readiness/up alerts cover service availability.

An idle chain records few WF transactions: a checkpoint AdvanceL1 each time
`advance_l1_frontier_stale_after_eligible_blocks` eligible Dogecoin blocks pass
(360 in the SDK Withdrawal Processor template, about six hours of mainnet blocks)
and an AdvanceL2 for each adopted batch. The WF/replay rules therefore have two
windows:

- `window` (60 minutes) applies while the withdrawal-processor in the same
  namespace reports eligible deposits or adopted, unpaid withdrawals at every
  minute of the window (`withdrawal_processor_public_{deposit,withdrawal}_eligible_backlog`
  from a valid snapshot under two minutes old). A minute without that evidence
  restarts it.
- `idleWindow` (8 hours) applies without that evidence. Keep it above the
  checkpoint interval: `advance_l1_frontier_stale_after_eligible_blocks` times the
  Dogecoin block interval, plus the time an AdvanceL1 takes to prove and sign.
  Setting `idleWindow` equal to `window` restores a single window that also
  fires on an idle chain.

`L2BatchHeightStalled` uses `businessAlerts.l2BatchStallSeconds` and needs
published work by default (see below).

An eth-da-submitter fee-spike wait (up to 6 hours by default) also holds back the
next AdvanceL2, so `L2BatchHeightStalled` and the Withdrawals health can fire during
a long spike when `businessAlerts.l2BatchStallSeconds` is shorter than the wait plus
the normal proving and adoption time. The rule keeps that page: the chain is not
adopting batches. Raise the window if the wait should stay quiet.

`businessAlerts.l2BatchRequirePendingWork` is `true` by default. The alert then
fires only if a published batch stayed ahead of that job for the whole window, which
is how the Withdrawals health rule already behaves. The defaults page when a
published batch stays unadopted for two hours. This matches the core recommendation
for AdvanceL2 age, which `AdvanceL2AdoptionDelayed` warns on after 30 minutes. With
the production submitter policy (an idle batch seals after up to 2 hours and is
published up to 1 hour later), adopted height can stay flat for more than two hours
on a healthy idle chain, and the gate keeps that quiet. Each job is compared with
the DA height separately, so one job catching up does not hide another that is
stuck.

A stall can also look idle to this rule: a DA publisher that has stopped
publishing, or a withdrawal-processor that has stopped recording published batches.
The first is covered by `EthDASubmitterNotReady` and `EthDAPublishBacklogStalled`.
The second has no separate alert. That height comes from the processor's local
database, so its snapshot stays valid and fresh. Without a valid, fresh DA height
the rule fires as before, and it also fires for a job with a height while the DA
inventory is empty. A chain that has not published a batch yet counts as idle. Set
the gate to `false` to page on any window without adoption. In that case, raise
`l2BatchStallSeconds` above the longest idle gap, which is about the batch seal
time plus the publication wait plus adoption time.

`ProofMaterializationQueueStalled` and `ProofWorkerQueueStalled` key on the age of
the oldest item, so they also fire while a large backlog drains normally. With
`businessAlerts.proofQueueRequireNoProgress: true`, `ProofWorkerQueueStalled` holds
while that proof family completed a proof within `maxAgeSeconds`.
`ProofMaterializationQueueStalled` holds while any proof or work item in the same
namespace completed in that window: a materialize item can wait on proofs of another
family, such as a batch on the proofs of its chunks, and with few workers those
proofs run one after another. The trade-off is that a queue growing faster than it
drains stays quiet here, and so does one stuck item while other work keeps finishing.
The gate reads the proof-coordinator metrics; when they are not scraped it never
holds, so enable the proof-coordinator ServiceMonitor.

`ProofWorkQueuedWithoutLiveWorkers` (warning) covers missing capacity directly: it
fires when claimable prove work has waited 20 minutes with no prover worker claiming
or heartbeating (the coordinator reports the queue after 5 minutes without a worker,
plus a 15 minute `for`). A scale-to-zero fleet that starts a worker within that time
stays quiet.

### Status page deadlines

`statusPage.publication.health.depositDeadlineSeconds`, `withdrawalDeadlineSeconds`
and `batchPublicationDeadlineSeconds` default to 0, which leaves that builtin rule
unconfigured: the component stays `operational` however long a queue gets. There is
no default that suits every deployment, so set them to the confirmed normal
processing time. The CLI projects them from `monitoring.statusPage.health`.

### Error and panic log alerts

`ServiceErrorLogs` (warning) and `ServicePanicOrFatalLogs` (critical) check
**every service** whose logs reach Loki in the Alloy namespace allowlist
(`alloy.logs.namespaces`, defaulting to the release namespace), except the retired
`rollup-explorer-backend`. Every minute they count matching lines over the last
5 minutes. `ServicePanicOrFatalLogs` fires on one line with no pending period.
`ServiceErrorLogs` needs at least `minLines` (default 5) in the window, held for
`for` (default `5m`), so isolated errors do not page; set
`alertTiming.rules.ServiceErrorLogs` to `{for: 0s, minLines: 1}` for the old behavior.
The count is per pod, and a burst that ends within the `for` period does not fire
however large it was.
`logAlerts.excludePatterns` mutes known-benign lines per service for the error rule
only. Patterns are Go RE2 expressions without backticks. JSON `level`/`severity`
and logfmt level fields distinguish ordinary errors from fatal/panic events;
plain error/fatal prefixes and Go/Rust panic headers are also recognized.
A fatal/panic line is excluded from the ordinary ERROR rule, including conflicting
JSON severity fields. ANSI colors are stripped and timestamp prefixes supported.
Notification delivery still follows the notification policy's wait/repeat timers.

Words inside INFO/WARN messages, query expressions, URLs and recovery messages
do not establish an error level. In particular, Grafana and Loki's successful
query logs must not trigger this rule simply because they contain its query.
Unstructured application messages without a recognized error/panic prefix are
not classified by this rule. JSON and logfmt parsing errors on other formats
are removed before counting, so plain-text logs do not fail metric evaluation.

The retired `rollup-last-batch-indexes` exporter module is excluded by its exact
module field. Other exporter errors remain monitored. This chart
has no rollup-explorer-specific metric alerts or dashboard panels. Its HTTP
polling module belonged to the separate `metrics-exporter` chart and is no longer
generated as of its version 0.1.9. This exclusion also covers installations still
running older exporter charts; changing the alert alone does not stop a poller.

Alert instances retain `namespace`, `service`, `pod`, and `container` so each
affected workload is listed. Notifications group business/log rules by folder,
environment, cluster, namespace, alert name, service and job. `job` separates
metric producers when a service label is absent; replicas share a notification.
The service fallback applies only to this chart's managed rules in its folder,
excludes resource scopes, and follows existing custom/resource routes. Existing
resource grouping and critical wait overrides remain unchanged. The fallback
uses the enabled `grafanaAlerting.defaultContactPoint.name` destination, waits
30 seconds, groups updates at 5 minutes, and repeats at 4 hours. Once created,
its routing and timing are UI-owned. A team-specific route that also matches
this folder does not prevent creation of the fallback for other services.
Review custom routes if they already combine services. Independent Alertmanager
groups include the same service/job, environment and cluster boundaries.

Resolved notifications state that the alert cleared instead of repeating its
firing description. A cleared log rule may mean its matching lines left the
5-minute window. `NoData` or `MissingSeries` does not prove service recovery;
notification text makes this explicit. Rule `noDataState` remains `OK` because
healthy filtering expressions normally return no series.

Set `grafanaAlerting.logs.enabled: false` to skip installing the log rules;
disabling the Loki datasource also skips them. Pause already-stored rules in
Grafana. External services need logs shipped with the workload labels above.

On upgrade the warning rule reuses the old `ServiceErrorOrPanickedLogs` UID.
Exactly known shipped queries, title, annotations and the former default
critical severity migrate to the new warning definition. A separate critical
panic/fatal rule is added. Operator-edited queries, titles or severities are
preserved and may need manual review; other labels, pause state, notification
settings and group interval remain operator-owned. Repeated upgrades are
idempotent. When splitting an existing rule, the new panic/fatal rule inherits
its pause state, custom routing labels and explicit notification settings.
Explicit pause overrides and backend selection take precedence; the new
critical severity is retained. With no predecessor, it starts enabled. After
creation, both rules can be edited independently.

Upgrades from native Prometheus application rules remove that chart resource
and seed Grafana rules. If an older installation still mounts alert provisioning
files through custom `grafana.alerting`, a sidecar, or extra volumes, remove that
configuration and restart Grafana first. File-provisioned rules cannot be
unlocked by an API header. Review old rules and any previously made copies in
Grafana before removing duplicates; this Job does not delete unrelated rules.

Validate changes locally with:

```shell
helm lint charts/scroll-monitor
# The test runner uses PyYAML, Helm, and Docker with the pinned Prometheus image.
python3 -m unittest discover -s charts/scroll-monitor/tests -p 'test_*.py'
SCROLL_MONITOR_LOKI_TEST=1 python3 -m unittest discover -s charts/scroll-monitor/tests -p 'test_log_alerts.py'
python3 charts/scroll-monitor/tests/run-alert-tests.py
```

The provisioned datasource UIDs are stable:

- Prometheus: `scroll-prometheus`
- Loki: `scroll-loki`

The bundled DogeOS dashboards are scoped to the services deployed by the
production stack:

| Dashboard coverage | Services | Source |
| --- | --- | --- |
| Native application metrics | `tso-service`, `withdrawal-processor`, `l1-interface`, `eth-da-submitter`, `cubesigner-signer`, `fee-oracle-0` | Prometheus ServiceMonitor or operator-managed scrape target |
| External native application metrics | `attestation-signer` | Operator-managed Prometheus scrape target |
| Exporter-backed application metrics | `dogecoin` | Prometheus metrics exporter |
| Runtime health and logs | All Kubernetes workloads | kube-state-metrics, cAdvisor, and Loki |

Dedicated dashboards cover `attestation-signer`, `proof-coordinator`, and
`cubesigner-signer`. Proof queue depth and age remain sourced from
`withdrawal-processor`, which owns and exports the durable work-item gauges;
the coordinator dashboard does not manufacture a second queue authority.

The signer dashboards and the coordinator's optional application panels select
application metrics through Prometheus `job` and
`instance` labels instead of Kubernetes-only labels. This lets the same panels
work for in-cluster ServiceMonitors and for Attestation Signers on external
hosts. External scrape targets are deliberately not configured by this chart.
Prometheus supplies the `instance` label from each target automatically, so no host
address needs to be committed to Helm values or dashboard JSON.

Attestation signers usually run on partner hosts: the partner kit binds its metrics
port to `127.0.0.1` and the signer only connects out to TSO, so this cluster normally
cannot read them. Their monitoring is therefore off by default. With
`attestationSignerMonitoring.enabled: false`, the `AttestationSigner*` alerts are paused
in Grafana and omitted from the Prometheus fallback, and `ExternalScrapeTargetDown`
ignores the `attestation-signer` job. TSO alerts such as `TSOSignerCommunicationFailures`
and `TSO<role>QuorumUnavailable` still report signers from TSO's side; the quorum alert
needs `businessAlerts.requiredSignersByRole`.

Where the hosts do serve metrics to this cluster, set `monitoring.attestationSigner` in
the deployment spec. The CLI then enables this switch and generates the scrape job in
`additionalScrapeConfigs`, keeping the addresses in the private deployment files:

```yaml
monitoring:
  attestationSigner:
    enabled: true
    targets:
      - <signer-1-host>:<metrics-port>
      - <signer-2-host>:<metrics-port>
      - <signer-3-host>:<metrics-port>
```

A target must be an address where the host really serves metrics, because a stale
scrape configuration reports `up == 0` forever. This chart does not own that
configuration, so remove a stale object created by hand in the cluster yourself.
Failures in jobs matching `externalTargetAlerts.jobRegex` raise the warning
`ExternalScrapeTargetDown` instead of the critical `MetricsTargetDown`.

Do not add host addresses to this chart. After Prometheus reloads successfully, the
Attestation Signer dashboard discovers the job and each `instance` value and shows
their individual `up` status.

The current dogeos-core metrics initializer exports Rust time histograms ending
in `_seconds` or `_latency_ms` as Prometheus buckets. Latency panels use
`histogram_quantile()` over bucket rates, with seconds and milliseconds kept in
their original units. Non-time distributions still need their exporter checked:
DA batch sizes use per-instance summary quantiles; Attestation Signer artifact
sizes use summaries in the current baseline and buckets in
[dogeos-core #1007](https://github.com/DogeOS69/dogeos-core/pull/1007). The artifact
size panel supports both without combining summary quantiles across instances.

The extended Attestation Signer queue/freshness panels and Proof Coordinator
application panels require #1007 and an image exposing its metrics. They remain
in clearly labelled collapsed rows. The coordinator's always-visible panels use
Kubernetes runtime state and WP-owned queues; Pod readiness is not claim-plane
readiness. Request-lifetime and work-attempt panels describe their different
timing boundaries explicitly.

See [the dashboard source review](DASHBOARD_REVIEW.md) for the per-dashboard
findings, source revisions, verification and remaining rollout requirements.
Service metric exposition examples belong in dogeos-core, not this repository.
The CubeSigner dashboard follows the metric contract merged in dogeos-core
#1009: it shows proof-fallback signs, policy denials, live policy evaluations,
the observed policy rule identity, and the two integrity counters that must
remain zero. CubeSigner deliberately does not register default Node.js process
metrics, so the dashboard does not query them.

All service dashboards provide a Prometheus datasource selector. Kubernetes
service dashboards use namespace variables; the signer/coordinator dashboards
use `job` and `instance` so they also work for external scrape targets.
Embedded indexer queries are additionally constrained to their owning service
job so identically named metrics from `l1-interface` and
`withdrawal-processor` are not merged accidentally.

The dedicated `reth` folder monitors the six Scroll L2 rollup-node workloads
deployed by the production example: two sequencers, two bootnodes, the internal
RPC service, and the public RPC service. Use **Scroll L2 Reth Fleet** for
multi-node health, chain-height divergence, derivation/L1-watcher progress,
resources, and logs. The other five dashboards are intended for a single-pod
drill-down.

The drill-down dashboards are Kubernetes adaptations of the official
`scroll-tech/rollup-node` dashboards at tag `v1.0.7-rc6` (commit
`bc3d5006c41b38cc442ebe92d1afc4285fc43ca1`), matching the rollup-node image
version used by the production values. The import is pinned and reproducible:

```shell
node charts/scroll-monitor/scripts/import-rollup-node-dashboards.mjs
```

Upstream source:
<https://github.com/scroll-tech/rollup-node/tree/v1.0.7-rc6/docker-compose/resource/dashboards>

## Discovery boundaries

Prometheus selects Helm-managed ServiceMonitors in its own namespace. This
keeps discovery scoped to the Scroll deployment namespace without requiring
monitoring-specific labels or version bumps in application charts.

An absent ServiceMonitor produces no `up` series at all; changing the Prometheus
selector cannot create a missing monitor. When an application's chart does not
provide one, `additionalServiceMonitors` can supply a monitor owned by this chart.
The bundled TSO entry is enabled by default because the TSO chart does not
create its own monitor. Disable this supplemental entry when TSO is intentionally
absent or another owner already scrapes it. The default is:

```yaml
additionalServiceMonitors:
  tso:
    enabled: true
```

The monitor selects the `tso-service` application/instance labels in the Helm
release namespace and scrapes `/metrics` every 30 seconds. Override `selector`
and `endpoints` for different service labels or named ports, or add other map
entries with the same structure. Ensure exactly one monitor owns each endpoint.
For an external Prometheus, its selector must include these monitors' labels
and namespace. Verify `up{job="tso-service"}` and
`tso_core_registered_signers_count` after an authorized deployment.

Alloy limits pod-log discovery to the release namespace by default. Set
`alloy.logs.namespaces` for an explicit namespace allowlist and
`alloy.logs.podLabels` to require matching pod labels.

## Required cluster services

The chart does not install an ingress controller or a dynamic volume
provisioner. The configured Grafana ingress requires nginx, and persistent
components require a usable StorageClass.

## Public health rules and collection coverage

See [the public status health design](../../docs/status-page-health-rules.md) for
the eight implemented component contracts, configurable failure/recovery windows,
missing-data handling, source inventory, and activation tests. Existing internal alert rules are not
implicitly suitable for public status or automatic recovery.

PodMonitor discovery now follows ServiceMonitor discovery: Helm instance labels
in the release namespace. This includes Blockscout's existing frontend
`/node-api/metrics` PodMonitor, which has no `release=scroll-monitor` label.
The eager-materializer production example enables its application-owned
ServiceMonitor; no supplemental duplicate is added here. These collection fixes
provide telemetry, not an end-to-end proof of user-facing availability.

The historical proof-coordinator review inspected a revision without a production
metrics endpoint. Verify the currently deployed image and scrape target; a
ServiceMonitor cannot add an application endpoint.
External public RPC/browser probes and monitor-loss detection remain prerequisites
for reliable public automation. None of this requires exposing private monitoring.


Component publication generation is available through `statusPage.publication`.
Each component defaults to automatic and may explicitly use manual or observe
mode. See [the publication configuration guide](../../docs/status-page-publication.md)
for the health-expression contract, private component bindings, evaluator publication,
verified recovery, private probe collection and independent heartbeat. No public rule is activated merely by
installing the default values.

## Dstack and GPU monitoring

Internal controller alerts, controller logs and ServiceMonitor discovery in
`dstack-system` are enabled by default. Apply the CLI-generated
`scroll-monitor-dstack.yaml` after production values to select a different
controller namespace. Set `dstack.enabled: false` to disable this integration. The Dstack/GPU dashboard is included with bundled dashboards,
even when dstack monitoring is disabled; unconnected panels show No data.
See [the integration guide](../../examples/dstack-monitoring/README.md).
This does not configure public status-page routing.

## Bridge health metrics adapter

The optional `bridgeHealth` adapter consumes core signing snapshot v1 through
Prometheus, with explicit target completeness and freshness checks. It supplies
read-only signing evidence and does not publish a global bridge status. See
[configuration, contract and tests](BRIDGE_HEALTH_ADAPTER.md).

### Core PR #1358 compatibility

Chart `0.1.41-dogeos` targets the core metrics contract at `7e3ee2877`.
Cached WP/TSO facts are filtered by source validity and success time before use;
removed historical totals and terminal inventory are no longer queried. See
[DASHBOARD_REVIEW.md](DASHBOARD_REVIEW.md#pr-1358-snapshot-contract-2026-10-02)
for the source mapping. The signing adapter still consumes schema v1 from
Prometheus. No new URL, credential or scroll-sdk-cli parameter is needed.

Run the semantic tests as well as the chart and Python checks:

```sh
SCROLL_STATUS_RUNTIME_TEST=1 python3 -m unittest discover -s charts/scroll-monitor/tests
python3 charts/scroll-monitor/tests/run-alert-tests.py
python3 charts/scroll-monitor/tests/check_dstack_alerts.py
helm lint charts/scroll-monitor
```

## Independent Alertmanager backend

Use `alerting.backend: prometheus` to evaluate metric rules in Prometheus and
forward Grafana LogQL alerts to the independent Alertmanager. See the
[migration and Secret configuration guide](../../docs/alertmanager-backend.md)
and [example overlay](../../examples/values/scroll-monitor-alertmanager.yaml).
Existing Grafana rules require a controlled ownership migration; changing the
value alone does not delete or pause previously provisioned rules.

## Alert ownership

Duplicate service checks and upstream rule families have one retained owner.
See [the ownership table](../../docs/alert-rule-ownership.md) for removed names,
cluster-wide replacements, and distinct conditions that remain monitored.

### Recovery CLTV runway

The shared service-alert pipeline includes recovery runway warning, critical and
stale-monitor rules for WP. They read the paired dogeos-core `recovery_runway`
metrics: the minimum blocks left before the recovery CLTV opens on any bridge
script WP tracks as funded. A quiet monitor means no tracked funded script is
near its recovery timelock; it does not cover dust or unmarked receipts.

`recoveryRunwayAlerts` sets `warningBlocks` and `criticalBlocks`. Defaults align
with the portal's 90/60 nominal days at 1,440 blocks/day; they are operator
policy, not protocol constants. Warning and critical fire only while the last
successful observation is under 15 minutes old, so a failing monitor keeps
the last known hazard up until the stale alert takes over. `RecoveryRunwayObservationStale`
fires after 10 minutes of failed or missing observations. If the observer stops
refreshing while its valid flag remains set, timestamp age starts the pending
period at 5 minutes and the alert fires at age 15 minutes, when the last-good
hazard expires. This avoids an unmonitored gap.
A target missing from Prometheus entirely is covered by the existing target alerts.

Core's `docs/runbooks/recovery-runway-monitor.md` documents metrics, limits and
response. These rules inherit existing service-alert enable/pause and routing;
this change configures no receiver or destination.

Stranded coins can hold the runway alerts. Since Core `v0.3.0-beta.11`, coins
recorded on a retired script that no WF transaction can spend (payments past
the script's deposit cutoff that would be valid deposits, extra bridge outputs
of a deposit, WF-marked bridge funding) are never drained on their own: they
wait for a full recovery sweep, and their script stays counted. As its CLTV
approaches, `RecoveryRunwayWarning` and then `RecoveryRunwayCritical` fire and
cannot resolve on their own. Triage the coins as for `RetiredKeyCoinsStranded`
below, confirm that only retired scripts with recorded stranded rows are within
`warningBlocks` of their CLTV, then silence the two alerts in Alertmanager with
a comment naming the script and the triage record. The metrics carry no
per-script labels, so the silence hides every other script too: keep it short,
as the runbook's "Runway held by stranded coins" describes. If the current
script, or a deprecating one the WP can still spend, is within `warningBlocks`,
the alert is real: do not silence it.

### Deprecating-key drain

After a key rotation, AdvanceL1 transactions must consume the old key's deposits
before the deposit scan passes the RotateKey's deposit cutoff height and the old
key retires. Two WP rules from dogeos-core's rotation runbook ("Deprecating-key
drain monitor") watch that drain:

- `DeprecatingKeyDrainBehind` (warning, 5m): coins remain on the deprecating key
  and the deposit scan is fewer than `drainMarginBlocks` Dogecoin blocks from the
  deposit cutoff height (including the last stretch in the cutoff block itself).
- `RetiredKeyCoinsStranded` (critical, 2m): more than `retiredBaseline` coins sit on
  scripts no WF transaction can spend. None is recovered on its own: since Core
  `v0.3.0-beta.11` they wait for a full recovery sweep of the lane, and no
  recovery spend is made just to return them. It keeps firing after the old key
  retires until the stranded rows are recorded and baselined.

`deprecatingKeyDrainAlerts` sets `drainMarginBlocks` (default 120, about two
hours), `retiredBaseline` (default 0; raise it only to the triaged count of
stranded rows recorded in the triage record, as the runbook describes) and `runbookUrl`. The chart
refuses to render with the former `drainMargin` key (WF transactions per coin):
remove it and set `drainMarginBlocks` instead. Both rules fire only while the WP's
`deprecating_key` observation is under 15 minutes old; a failed or stale read is
reported by `WPProtocolObservationUnavailable`. They inherit the service-alert
enable/pause and routing.

### Withdrawal bound

The eth-da-submitter seals so that one DA transaction, and so one AdvanceL2, adopts
at most `[batch].max_withdrawals_per_da_tx` withdrawals (4,500 by default). The
withdrawal-processor then pays the adopted withdrawals in its following
transactions, the pay-down. Five rules watch the limit and the pay-down; they
follow the recommendations in dogeos-core's
`docs/engineering/core-health-observability.md`:

- `WithdrawalBacklogAboveDALimit` (critical, 10m): adopted, unpaid withdrawals
  exceed `maxWithdrawalsPerDaTx`. A DA transaction was sealed above the limit, or
  pay-down has stopped. On a withdrawal-processor that exports its
  `pending_withdrawal_warn_count`, `PendingWithdrawalsAboveWarnLevel` (see
  "Pending queues") pages instead, and this rule stays quiet.
- `WithdrawalBacklogPastOnePayDown` (warning, 1h): the same count stays above
  `payDownCapacity`, about what one pay-down transaction clears with no deposits.
  A full deposit window pays only the reserve per transaction, so the hour allows
  a slow pay-down. It stays up next to the critical rule.
- `WithdrawalBacklogUnobserved` (warning, 10m): the count is invalid, older than
  five minutes, or missing from a withdrawal-processor that exports protocol
  metrics. The two backlog rules cannot evaluate while it fires.
- `AdvanceL2AdoptionDelayed` (warning): a published batch stayed ahead of the
  adopted batch height for 30 minutes and no batch was adopted in that time.
  `L2BatchHeightStalled` pages for the same condition after
  `businessAlerts.l2BatchStallSeconds`, so this chart adds no second page.
- `EthDASingleBlockOverWithdrawalLimit` (critical): one L2 block carried more
  withdrawals than the limit and was published in a DA transaction of its own.
  It stays up for the one-hour window after the event.

`withdrawalBoundAlerts` sets `maxWithdrawalsPerDaTx` (default 4500) and
`payDownCapacity` (default 2745). Keep `maxWithdrawalsPerDaTx` equal to the
submitter's limit: these are deployment thresholds, not values read from the
service. The backlog is the withdrawal-processor's lower bound, which counts
adopted withdrawals only. A count above the limit shows that adoption and
pay-down are not keeping the designed bound; it does not prove an outage.

Core creates the single-block counter on its first event. The rule reads a
scraped submitter without the counter as zero, so the first event counts, a
restart is a reset and a failed scrape is a gap. This needs the submitter's job
name to contain `eth-da-submitter`; under another name the first event after
each start is missed.
The rules inherit the service-alert enable/pause and routing.

### Pending queues

Every AdvanceL2 witness hashes the remaining pending-deposit suffix and every WF
witness the remaining pending-withdrawal suffix, so proving cost grows with both
queues. Newer withdrawal-processor images export each queue size from the newest
canonical replay state next to its limit. Four rules in
`dogeos.services.pending-queues` compare the two series, following dogeos-core's
`docs/engineering/core-health-observability.md` ("Queue sizes against their limits"):

- `PendingDepositHeadroomLow` (warning, 10m): less than `depositHeadroomFraction`
  of the protocol's pending-deposit cap (`MAX_PENDING_DEPOSITS`) is free. L2 relay
  or AdvanceL2 adoption is lagging.
- `PendingDepositCapReached` (critical, 10m): the queue is at the cap. No further
  deposit can be queued until AdvanceL2 adopts deposits, and the deposit anchor
  stops moving, so no key rotation should be approved meanwhile.
- `PendingWithdrawalsAboveWarnLevel` (critical, 10m): adopted, unfulfilled
  withdrawals exceed the withdrawal-processor's `pending_withdrawal_warn_count`
  (default 4,500). The protocol has no maximum on this queue; the level is the
  operator's. Equal to the level is normal right after a full DA transaction.
- `PendingQueueSizesUnobserved` (warning, 10m): the withdrawal-processor exports
  the limits but no size, because its replay snapshot has not refreshed since
  startup. An invalid or stale snapshot is reported by
  `WPProtocolObservationUnavailable`.

The sizes are used only while the replay snapshot is valid and younger than five
minutes (`snapshotMaxAgeSeconds`). The deposit rules read the pending count rather
than the exported headroom, because an empty replay state publishes a zero
headroom. Older images export neither series, and the rules stay quiet.

`pendingQueueAlerts.depositHeadroomFraction` (default 0.2) sets the deposit warning.
Once the witness-growth benchmark gives a measured pending-deposit count K for the
deployed prover, set it to `1 - K / cap`; for withdrawals, lower the
withdrawal-processor's `pending_withdrawal_warn_count` instead. Set the fraction in
a values file or with `--set-json`: `--set` passes it as a string. The rules inherit
the service-alert enable/pause and routing.

## Optional alert timing

Production values can override each alert's pending period, query window and
age/latency thresholds through `alertTiming.rules`, and evaluation intervals
through `alertTiming.groupIntervals`. Omitted settings retain existing defaults.
See [Alert timing configuration](ALERT_TIMING.md) for examples, the complete
rule/default catalog, existing shared settings and Grafana upgrade behavior.
