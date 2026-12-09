{{/* A regexp stage labels a matching line, so one pipeline can drop it for one service only. */}}
{{- define "scroll-monitor.logErrorExcludes" -}}
{{- $index := 0 -}}
{{- range $service := keys .Values.logAlerts.excludePatterns | sortAlpha -}}
{{- if not (regexMatch "^[A-Za-z0-9][A-Za-z0-9._-]*$" $service) -}}
{{- fail (printf "logAlerts.excludePatterns service name %q is invalid" $service) -}}
{{- end -}}
{{- range $pattern := index $.Values.logAlerts.excludePatterns $service -}}
{{- if or (not (kindIs "string" $pattern)) (not $pattern) (contains "`" $pattern) -}}
{{- fail (printf "logAlerts.excludePatterns.%s must list nonempty strings without backticks" $service) -}}
{{- end -}}
{{- if regexMatch "[\r\n]" $pattern -}}
{{- fail (printf "logAlerts.excludePatterns.%s must list single-line expressions" $service) -}}
{{- end -}}
{{/* Loki rejects the whole query on a bad expression, so fail the render instead. */}}
{{- $_ := mustRegexMatch $pattern "" -}}
{{- printf "\n          | regexp `(?P<alert_excluded_%d>%s)`\n          | service!=%q or alert_excluded_%d=\"\"" $index $pattern $service $index -}}
{{- $index = add1 $index -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* Explicit overrides are authoritative, including for existing Grafana rules. */}}
{{- define "scroll-monitor.pauseRules" -}}
{{- $pauses := dict -}}
{{- if eq (toString .Values.recoveryRunwayAlerts.observationStaleEnabled) "false" -}}
{{- $_ := set $pauses "RecoveryRunwayObservationStale" true -}}
{{- end -}}
{{/* Set both ways, so turning the switch back on resumes existing Grafana rules. */}}
{{- range $alert := list "AttestationSignerNotReady" "AttestationSignerTerminalFailure" "AttestationSignerSigningFailures" "AttestationSignerCallbackFailures" -}}
{{- $_ := set $pauses $alert (not $.Values.attestationSignerMonitoring.enabled) -}}
{{- end -}}
{{- if not .Values.balanceMonitoring.ethereum.feeOracle.enabled -}}
{{- $_ := set $pauses "FeeOracleAccountBalanceLow" true -}}
{{- $_ := set $pauses "FeeOracleBalanceMonitorMissing" true -}}
{{- end -}}
{{- if not .Values.balanceMonitoring.ethereum.ethDaSubmitter.enabled -}}
{{- $_ := set $pauses "EthDASubmitterAccountBalanceLow" true -}}
{{- $_ := set $pauses "EthDASubmitterBalanceMonitorMissing" true -}}
{{- end -}}
{{- mergeOverwrite $pauses .Values.grafanaAlerting.pauseRules | toYaml -}}
{{- end -}}

{{/* One configured window for diagnostic alerts and public health evaluation. */}}
{{- define "scroll-monitor.l2BatchProgress" -}}
{{- $seconds := .Values.businessAlerts.l2BatchStallSeconds -}}
{{- if or (kindIs "string" $seconds) (not (regexMatch "^[0-9]+$" (toString $seconds))) (lt (int $seconds) 60) -}}
{{- fail "businessAlerts.l2BatchStallSeconds must be an integer of at least 60 seconds" -}}
{{- end -}}
{{- $progress := .Files.Get "scripts/l2-batch-progress.json" | fromJson -}}
{{- $_ := set $progress "windowSeconds" (int $seconds) -}}
{{- $progress | toJson -}}
{{- end -}}

{{/* Cached facts require source success and age, not just a fresh scrape. */}}
{{- define "scroll-monitor.snapshotGuard" -}}
{{- printf "(%s == 1 and on (namespace, job, instance) (%s <= time() and time() - %s < __TIME_snapshotMaxAgeSeconds__) and on (namespace, job, instance) (up == 1))" .valid .timestamp .timestamp -}}
{{- end -}}

{{/* Keep Grafana and Prometheus fallback definitions identical. */}}
{{- define "scroll-monitor.metricGroups" -}}
{{/* Reconstruct the shipped confirmation query only for conservative migration.
     Legacy values are accepted here but never affect the new stall expression. */}}
{{- $legacyDepths := .Values.dogecoinIndexerAlerts.confirmationsByJob | default (dict "l1-interface" 6 "withdrawal-processor" 6) -}}
{{- $legacyThreshold := 12 -}}
{{- if hasKey .Values.dogecoinIndexerAlerts "maxExcessLagBlocks" -}}
{{- $legacyThreshold = .Values.dogecoinIndexerAlerts.maxExcessLagBlocks -}}
{{- end -}}
{{- $indexerQueries := list -}}
{{- range $job, $confirmations := $legacyDepths -}}
{{- $indexerQueries = append $indexerQueries (printf "clamp_min((max by (namespace) (dogecoin_chain_block_height) - on (namespace) group_right max by (namespace, job) (indexer_dogecoin_last_synced_block{job=%s})) - %v, 0) > %v" ($job | quote) $confirmations $legacyThreshold) -}}
{{- end -}}
{{- $metric := printf "indexer_dogecoin_last_synced_block{job=~%s}" (.Values.dogecoinIndexerAlerts.jobRegex | quote) -}}
{{- $l2 := include "scroll-monitor.l2BatchProgress" . | fromJson -}}
{{- $l2Progress := $l2.expr | replace "__SELECTOR__" $l2.selector | replace "__LABELS__" "namespace, job" | replace "__WINDOW__" (printf "%ds" (int $l2.windowSeconds)) -}}
{{/* Idle means some minute in the window had no published batch ahead of this job.
     Only a valid, fresh DA height counts: an invalid snapshot proves nothing and missing
     evidence is not idle, so the alert still fires in those cases. It also fires for a
     job with a height while the DA inventory is empty; both at zero is a chain that has
     not published yet. A height that matches because the withdrawal-processor stopped
     recording new batches does look idle; the README warns about this. */}}
{{- $l2Gate := "" -}}
{{- if .Values.businessAlerts.l2BatchRequirePendingWork -}}
{{- $latestDa := "max by (namespace) (withdrawal_processor_protocol_latest_da_batch_height and on (namespace, job, instance) __WP_L2_VALID__)" -}}
{{- $jobHeight := printf "max by (namespace, job) (%s)" $l2.selector -}}
{{- $l2Gate = printf " unless on (namespace, job) (min_over_time(((%s > bool on (namespace) group_right %s) unless on (namespace, job) (%s > 0 and on (namespace) (%s == 0)))[%ds:1m]) == 0)" $latestDa $jobHeight $jobHeight $latestDa (int $l2.windowSeconds) -}}
{{- end -}}
{{- $groups := (.Files.Get "alerts/dogeos.yaml" | replace "__L2_BATCH_PROGRESS__" $l2Progress | replace "__L2_BATCH_PENDING_GATE__" $l2Gate | replace "__L2_BATCH_STALL_SECONDS__" (toString (int $l2.windowSeconds)) | replace "__INDEXER_METRIC__" $metric | replace "__LEGACY_INDEXER_LAG_EXPR__" (join " or " $indexerQueries) | replace "__INDEXER_MAX_EXCESS_LAG__" (toString $legacyThreshold) | fromYaml).groups -}}
{{- $externalJobs := .Values.externalTargetAlerts.jobRegex -}}
{{- if or (not (kindIs "string" $externalJobs)) (not $externalJobs) -}}
{{- fail "externalTargetAlerts.jobRegex must be a nonempty Prometheus regular expression" -}}
{{- end -}}
{{/* The value lands in a plain YAML scalar, where whitespace or # would cut the rule short. */}}
{{- if regexMatch "[\\s#]" $externalJobs -}}
{{- fail "externalTargetAlerts.jobRegex must not contain whitespace or #" -}}
{{- end -}}
{{- $_ := mustRegexMatch $externalJobs "" -}}
{{- $signerExclude := ternary "" ",job!=\"attestation-signer\"" .Values.attestationSignerMonitoring.enabled -}}
{{- $groups = concat $groups (.Files.Get "alerts/monitoring.yaml" | replace "__EXTERNAL_TARGET_JOBS__" ($externalJobs | quote) | replace "__ATTESTATION_SIGNER_EXCLUDE__" $signerExclude | fromYaml).groups -}}
{{- if and .Values.statusPage.enabled (ge (int ((.Values.statusPage.generated | default dict).version | default 0)) 3) ((.Values.statusPage.publication | default dict).delivery | default dict).enabled -}}
{{- $statusService := printf "%s-status-delivery" .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- $statusAlerts := .Files.Get "alerts/status-page.yaml" | replace "__STATUS_NAMESPACE__" .Release.Namespace | replace "__STATUS_SERVICE__" $statusService | fromYaml -}}
{{- $groups = concat $groups $statusAlerts.groups -}}
{{- end -}}
{{- $selector := printf "namespace=%s, pod=~%s, pod!~%s" (.Release.Namespace | quote) (.Values.businessPodAlerts.podNameRegex | quote) (.Values.businessPodAlerts.excludePodNameRegex | quote) -}}
{{- range $section, $file := dict "diskAlerts" "disks" "resourceAlerts" "resources" "businessPodAlerts" "business-pods" -}}
{{- $settings := index $.Values $section -}}
{{- if $settings.enabled -}}
{{- $source := $.Files.Get (printf "alerts/%s.yaml" $file) | replace "__NAMESPACE__" ($.Release.Namespace | quote) | replace "__POD_SELECTOR__" $selector | replace "__DISK_EXCLUDE_MOUNT__" ($.Values.diskAlerts.excludeMountpointRegex | quote) | replace "__DISK_KUBELET_MOUNT__" ($.Values.diskAlerts.kubeletMountpointRegex | quote) | replace "__WORKLOAD_REGEX__" ($.Values.businessPodAlerts.workloadNameRegex | quote) -}}
{{- range $key, $value := $settings -}}
{{- $source = replace (printf "__%s.%s__" $section $key) (toString $value) $source -}}
{{- end -}}
{{- $groups = concat $groups ($source | fromYaml).groups -}}
{{- end -}}
{{- end -}}
{{- if .Values.businessAlerts.enabled -}}
{{- $business := .Files.Get "alerts/business.yaml" | replace "__JOB_MAX_AGE__" (toString .Values.businessAlerts.jobMaxAgeSeconds) | replace "__PROOF_STUCK_FOR__" .Values.businessAlerts.proofStuckFor | replace "__RECOVERY_FOR__" .Values.businessAlerts.recoveryFor | replace "__SIGNER_FAILURE_FOR__" .Values.businessAlerts.signerFailureFor | replace "__PUBLICATION_DEADLINE__" (toString .Values.businessAlerts.publicationDeadlineSeconds) | fromYaml -}}
{{- $groups = concat $groups $business.groups -}}
{{- $quorum := list -}}
{{- range $role, $threshold := .Values.businessAlerts.requiredSignersByRole -}}
{{- $previous := printf "max by (namespace, job) (tso_core_registered_signers_by_role{role=%s}) < %v or (max by (namespace, job) (tso_core_registered_signers_count) unless max by (namespace, job) (tso_core_registered_signers_by_role{role=%s}))" ($role | quote) $threshold ($role | quote) -}}
{{- $expr := printf "max by (namespace, job, instance) (tso_core_registered_signers_by_role{role=%s} and on (namespace, job, instance) __TSO_REGISTRY_VALID__) < %v" ($role | quote) $threshold -}}
{{- $quorum = append $quorum (dict "alert" (printf "TSO%sQuorumUnavailable" $role) "expr" $expr "previousExpr" $previous "for" "5m" "labels" (dict "severity" "critical" "service" "tso-service" "role" $role) "annotations" (dict "summary" (printf "TSO %s signer quorum is unavailable." $role) "description" (printf "Registered %s signers are below the configured requirement of %v. Check signer registration and policy thresholds." $role $threshold))) -}}
{{- end -}}
{{- if $quorum -}}
{{- $groups = append $groups (dict "name" "dogeos.quorum" "interval" "1m" "rules" $quorum) -}}
{{- end -}}
{{- end -}}
{{- if .Values.balanceMonitoring.enabled -}}
{{- $balances := .Files.Get "alerts/balances.yaml" | replace "__FEE_ORACLE_MIN_ETH__" (toString .Values.balanceMonitoring.ethereum.feeOracle.minimumEth) | replace "__ETH_DA_MIN_ETH__" (toString .Values.balanceMonitoring.ethereum.ethDaSubmitter.minimumEth) | fromYaml -}}
{{- $groups = concat $groups $balances.groups -}}
{{- if .Values.balanceMonitoring.feeWallet.enabled -}}
{{- $wallet := .Files.Get "alerts/fee-wallet.yaml" | replace "__MIN_DOGE__" (toString .Values.balanceMonitoring.feeWallet.minimumDoge) | replace "__JOB_REGEX__" .Values.balanceMonitoring.feeWallet.jobRegex | fromYaml -}}
{{- $groups = concat $groups $wallet.groups -}}
{{- end -}}
{{- end -}}
{{/* Prometheus has no pause state. Omit paused diagnostics from its fallback. */}}
{{- $grafanaManaged := and (eq .Values.alerting.backend "grafana") .Values.grafana.enabled .Values.grafanaAlerting.enabled -}}
{{- if and .Values.serviceAlerts.enabled (or $grafanaManaged (not .Values.serviceAlerts.paused)) -}}
{{- range $path, $_ := .Files.Glob "alerts/services/*.yaml" -}}
{{- $mode := $.Values.serviceAlerts.cubesignerPolicyMode -}}
{{- if not (has $mode (list "transport_only" "production_verifier_key_policy")) -}}
{{- fail "serviceAlerts.cubesignerPolicyMode must match the CubeSigner runtime mode" -}}
{{- end -}}
{{- $policyRequired := ternary "0" "1" (eq $mode "transport_only") -}}
{{- $runway := $.Values.recoveryRunwayAlerts -}}
{{- if or (le (int $runway.criticalBlocks) 0) (le (int $runway.warningBlocks) (int $runway.criticalBlocks)) (ge (int $runway.warningBlocks) 500000000) -}}
{{- fail "recoveryRunwayAlerts requires 0 < criticalBlocks < warningBlocks < 500000000" -}}
{{- end -}}
{{- $drain := $.Values.deprecatingKeyDrainAlerts -}}
{{- if or (le (int $drain.drainMarginBlocks) 0) (lt (int $drain.retiredBaseline) 0) (not $drain.runbookUrl) -}}
{{- fail "deprecatingKeyDrainAlerts requires drainMarginBlocks > 0, retiredBaseline >= 0 and a runbookUrl" -}}
{{- end -}}
{{- $bound := $.Values.withdrawalBoundAlerts -}}
{{- range $key := list "maxWithdrawalsPerDaTx" "payDownCapacity" -}}
{{- $value := index $bound $key -}}
{{/* Helm reads YAML numbers as floats, which print as 1e+06 from a million up. */}}
{{- if or (not (has (kindOf $value) (list "float64" "int64" "int"))) (ne (float64 $value) (float64 (int64 $value))) (le (int64 $value) 0) -}}
{{- fail (printf "withdrawalBoundAlerts.%s must be a positive integer" $key) -}}
{{- end -}}
{{- end -}}
{{- if gt (int64 $bound.payDownCapacity) (int64 $bound.maxWithdrawalsPerDaTx) -}}
{{- fail "withdrawalBoundAlerts.payDownCapacity must not exceed maxWithdrawalsPerDaTx" -}}
{{- end -}}
{{- $headroom := $.Values.pendingQueueAlerts.depositHeadroomFraction -}}
{{- if or (not (has (kindOf $headroom) (list "float64" "int64" "int"))) (le (float64 $headroom) 0.0) (ge (float64 $headroom) 1.0) -}}
{{- fail "pendingQueueAlerts.depositHeadroomFraction must be a number between 0 and 1" -}}
{{- end -}}
{{/* A completion inside the age window means the queue is draining. Missing
     completion metrics do not suppress the alert. A materialize item can wait
     on proofs of another family (a batch on its chunks), so any completed
     proof or work item in the namespace counts as progress for that rule. */}}
{{- $materializeGate := "" -}}
{{- $proveGate := "" -}}
{{- if $.Values.businessAlerts.proofQueueRequireNoProgress -}}
{{- $materializeGate = ` unless on (namespace) ((sum by (namespace) (increase(proof_coordinator_work_items_total{outcome=\"success\"}[__TIME_maxAgeSeconds__s])) > 0) or (sum by (namespace) (increase(proof_coordinator_prove_attempts_ended_total{cause=\"succeeded\"}[__TIME_maxAgeSeconds__s])) > 0))` -}}
{{- $proveGate = ` unless on (namespace, proof_family) (sum by (namespace, proof_family) (increase(proof_coordinator_prove_attempts_ended_total{cause=\"succeeded\"}[__TIME_maxAgeSeconds__s])) > 0)` -}}
{{- end -}}
{{- $serviceGroups := ($.Files.Get $path | replace "__PROOF_MATERIALIZE_PROGRESS_GATE__" $materializeGate | replace "__PROOF_PROVE_PROGRESS_GATE__" $proveGate | replace "__CUBESIGNER_POLICY_REQUIRED__" $policyRequired | replace "__RUNWAY_WARN_BLOCKS__" (toString (int $runway.warningBlocks)) | replace "__RUNWAY_CRITICAL_BLOCKS__" (toString (int $runway.criticalBlocks)) | replace "__RUNWAY_RUNBOOK__" ($runway.runbookUrl | quote) | replace "__DRAIN_MARGIN_BLOCKS__" (toString (int $drain.drainMarginBlocks)) | replace "__RETIRED_BASELINE__" (toString (int $drain.retiredBaseline)) | replace "__ROTATION_RUNBOOK__" ($drain.runbookUrl | quote) | replace "__WITHDRAWAL_DA_LIMIT__" (toString (int64 $bound.maxWithdrawalsPerDaTx)) | replace "__WITHDRAWAL_PAY_DOWN_CAPACITY__" (toString (int64 $bound.payDownCapacity)) | replace "__DEPOSIT_HEADROOM_FRACTION__" (toString (float64 $headroom)) | fromYaml).groups -}}
{{- if $grafanaManaged -}}
{{- range $group := $serviceGroups -}}
{{- range $rule := $group.rules -}}
{{- $_ := set $rule "isPaused" $.Values.serviceAlerts.paused -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- $groups = concat $groups $serviceGroups -}}
{{- end -}}
{{- end -}}
{{- if and .Values.dstack.enabled .Values.dstack.alerts.enabled -}}
{{- $dstack := .Files.Get "alerts/dstack.yaml" | replace "__DSTACK_NAMESPACE__" .Values.dstack.namespace | replace "__DSTACK_CONTROLLER__" .Values.dstack.controllerName | replace "__DSTACK_UNAVAILABLE_FOR__" .Values.dstack.alerts.unavailableFor | replace "__DSTACK_FAILED_RUNS__" (toString .Values.dstack.alerts.failedRunsThreshold) | fromYaml -}}
{{- $groups = concat $groups $dstack.groups -}}
{{- if .Values.dstack.gpuHosts.enabled -}}
{{- $hostGroups := include "scroll-monitor.dstackHostRules" . | fromYaml -}}
{{- $groups = concat $groups $hostGroups.groups -}}
{{- end -}}
{{- end -}}
{{- $guards := dict -}}
{{- $_ := set $guards "__TSO_REGISTRY_VALID__" (include "scroll-monitor.snapshotGuard" (dict "valid" "tso_core_registry_snapshot_valid" "timestamp" "tso_core_registry_snapshot_timestamp_seconds")) -}}
{{- $_ := set $guards "__TSO_STATUS_VALID__" (include "scroll-monitor.snapshotGuard" (dict "valid" "tso_core_metrics_snapshot_valid" "timestamp" "tso_core_observation_timestamp_seconds")) -}}
{{- $_ := set $guards "__WP_WITHDRAWAL_BACKLOG_VALID__" (include "scroll-monitor.snapshotGuard" (dict "valid" "withdrawal_processor_public_withdrawal_backlog_lower_bound_valid" "timestamp" "withdrawal_processor_public_withdrawal_backlog_lower_bound_timestamp_seconds")) -}}
{{- range $component := list "deposit" "withdrawal" -}}
{{- $_ := set $guards (printf "__WP_PUBLIC_%s_VALID__" (upper $component)) (include "scroll-monitor.snapshotGuard" (dict "valid" (printf "withdrawal_processor_public_%s_snapshot_valid" $component) "timestamp" (printf "withdrawal_processor_public_%s_snapshot_timestamp_seconds" $component))) -}}
{{- end -}}
{{- range $source := list "jobs" "job_head" "proof_work" "wf_unconfirmed" "l2" "replay" -}}
{{- $_ := set $guards (printf "__WP_%s_VALID__" (upper $source)) (include "scroll-monitor.snapshotGuard" (dict "valid" (printf "withdrawal_processor_protocol_snapshot_valid{source=%s}" ($source | quote)) "timestamp" (printf "withdrawal_processor_protocol_snapshot_timestamp_seconds{source=%s}" ($source | quote)))) -}}
{{- end -}}
{{/* Apply explicit pauses to Grafana and omit them in the Prometheus fallback. */}}
{{- $pauses := include "scroll-monitor.pauseRules" . | fromYaml -}}
{{- $filteredGroups := list -}}
{{- range $group := $groups -}}
{{- $rules := list -}}
{{- range $rule := $group.rules -}}
{{- range $marker, $guard := $guards -}}
{{- if contains $marker $rule.expr -}}
{{- $parameters := $rule.timing | default dict -}}
{{- if not (hasKey $parameters "snapshotMaxAgeSeconds") -}}
{{- $_ := set $parameters "snapshotMaxAgeSeconds" 120 -}}
{{- end -}}
{{- $_ := set $rule "timing" $parameters -}}
{{- $_ := set $rule "expr" (replace $marker $guard $rule.expr) -}}
{{- end -}}
{{- end -}}
{{/* Expand historical expressions too, so exact-match Grafana migration works. */}}
{{- if hasKey $rule "previousExpr" -}}
{{- $previous := $rule.previousExpr -}}
{{- $expanded := list -}}
{{- range $expr := (ternary $previous (list $previous) (kindIs "slice" $previous)) -}}
{{- range $marker, $guard := $guards -}}
{{- $expr = replace $marker (replace "__TIME_snapshotMaxAgeSeconds__" "120" $guard) $expr -}}
{{- end -}}
{{- $expanded = append $expanded $expr -}}
{{- end -}}
{{- $_ := set $rule "previousExpr" (ternary $expanded (first $expanded) (kindIs "slice" $previous)) -}}
{{- end -}}
{{- if hasKey $pauses $rule.alert -}}
{{- $_ := set $rule "isPaused" (index $pauses $rule.alert) -}}
{{- end -}}
{{- if or $grafanaManaged (not ($rule.isPaused | default false)) -}}
{{- if not $grafanaManaged -}}
{{- $_ := unset $rule "previousExpr" -}}
{{- $_ := unset $rule "previousAnnotations" -}}
{{- $_ := unset $rule "previousFor" -}}
{{- $_ := unset $rule "inheritOperatorSettingsFrom" -}}
{{- $_ := unset $rule "isPaused" -}}
{{- end -}}
{{- $rules = append $rules $rule -}}
{{- end -}}
{{- end -}}
{{- if $rules -}}
{{- $_ := set $group "rules" $rules -}}
{{- $filteredGroups = append $filteredGroups $group -}}
{{- end -}}
{{- end -}}
{{- include "scroll-monitor.applyAlertTiming" (dict "root" . "groups" $filteredGroups) -}}
{{- end -}}
