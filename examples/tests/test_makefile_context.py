"""Check expanded recipes and stubbed installation ordering without a cluster."""
import os
import pathlib
import re
import shlex
import subprocess
import tempfile
import unittest


MAKEFILE = pathlib.Path(__file__).resolve().parents[1] / 'Makefile.example'


class MakefileContextTests(unittest.TestCase):
    def expanded_commands(self, context, namespace, override=None, targets=None, files=()):
        source = MAKEFILE.read_text().replace('KUBE_CONTEXT ?=\n', f'KUBE_CONTEXT ?= {context}\n')
        source = source.replace('NAMESPACE ?= default\n', f'NAMESPACE ?= {namespace}\n')
        if targets is None:
            targets = re.findall(r'^([a-z][a-z0-9-]*):', source, re.MULTILINE)
        with tempfile.TemporaryDirectory(prefix='make-context-test-') as directory:
            contents = files if isinstance(files, dict) else dict.fromkeys(files, '{}\n')
            for filename, content in contents.items():
                fixture = pathlib.Path(directory) / filename
                fixture.parent.mkdir(parents=True, exist_ok=True)
                fixture.write_text(content)
            makefile = pathlib.Path(directory) / 'Makefile'
            makefile.write_text(source)
            args = ['make', '--no-print-directory', '-n', '-f', str(makefile)]
            if override:
                args += [f'{key}={value}' for key, value in override.items()]
            result = subprocess.run(args + targets, cwd=directory, text=True,
                                    capture_output=True, check=True)
        # Join continued recipe lines before parsing; nested make output is included.
        expanded = re.sub(r'\\\n\s*', ' ', result.stdout)
        return [shlex.split(line) for line in expanded.splitlines()
                if line.startswith(('helm ', 'kubectl '))]

    def assert_context(self, commands, context, namespace):
        self.assertGreater(len(commands), 50)
        for command in commands:
            if command[:2] == ['helm', 'repo']:
                continue  # Repository metadata operations do not target a cluster.
            with self.subTest(command=command[:5]):
                flag = '--kube-context' if command[0] == 'helm' else '--context'
                self.assertEqual(command.count(flag), 1)
                self.assertEqual(command[command.index(flag) + 1], context)
                self.assertEqual(command[command.index('-n') + 1], namespace)

    def test_header_context_and_namespace_reach_all_cluster_commands(self):
        self.assert_context(self.expanded_commands('header-cluster', 'header-ns'),
                            'header-cluster', 'header-ns')

    def test_command_line_overrides_reach_recursive_targets(self):
        overrides = {'KUBE_CONTEXT': 'arn:aws:eks:us-east-1:123456789012:cluster/selected',
                     'NAMESPACE': 'selected-ns'}
        self.assert_context(self.expanded_commands('header-cluster', 'header-ns', overrides),
                            overrides['KUBE_CONTEXT'], overrides['NAMESPACE'])

    def test_empty_context_is_an_empty_argument_not_the_next_option(self):
        self.assert_context(self.expanded_commands('', 'default'), '', 'default')

    def test_reth_installs_use_the_bundled_chart_version(self):
        chart = MAKEFILE.parent.parent / 'charts/l2-reth/Chart.yaml'
        version = re.search(r'^version:\s*(\S+)', chart.read_text(), re.MULTILINE)[1]
        commands = self.expanded_commands('selected', 'chain', targets=[
            'install-l2-reth-bootnode', 'install-l2-reth-rpc', 'install-l2-reth-sequencer',
        ])
        self.assertTrue(commands)
        for command in commands:
            self.assertEqual(command[command.index('--version') + 1], version)

    def test_preinstalls_runs_before_contracts_and_waits_for_the_hook(self):
        commands = self.expanded_commands('selected', 'chain', targets=['install-chain-contracts'])
        preinstalls = next(command for command in commands if 'preinstalls' in command)
        contracts = next(command for command in commands if 'contracts' in command)
        self.assertLess(commands.index(preinstalls), commands.index(contracts))
        self.assertIn('values/preinstalls-production.yaml', preinstalls)
        self.assertEqual(preinstalls[preinstalls.index('--timeout') + 1], '20m')
        self.assertNotIn('--no-hooks', preinstalls)
        # Each recursive make is a separate recipe: failure must stop chain deployment.
        source = MAKEFILE.read_text()
        self.assertIn('\t$(MAKE) -f $(firstword $(MAKEFILE_LIST)) install-preinstalls\n'
                      '\t$(MAKE) -f $(firstword $(MAKEFILE_LIST)) install-contracts\n', source)

    def test_application_install_excludes_independent_optional_and_chain_actions(self):
        commands = self.expanded_commands('selected', 'chain', targets=['install-scroll-core', 'reconcile-proof-services', 'install-frontends'])
        releases = [c[c.index('-i') + 1] for c in commands if 'upgrade' in c]
        for excluded in ['dogecoin-testnet', 'blockbook-testnet', 'preinstalls', 'contracts', 'testnet-activity-helper', 'blockscout']:
            self.assertNotIn(excluded, releases)
        self.assertLess(releases.index('scroll-monitor'), releases.index('l1-interface'))
        self.assertLess(releases.index('tso-service'), releases.index('withdrawal-processor'))
        self.assertEqual(releases.count('eth-da-submitter'), 1)
        self.assertFalse(any('run' in c for c in commands))
        source = MAKEFILE.read_text()
        self.assertNotIn('fund-accounts', source)
        self.assertNotIn('dogecoin-wallet-import', source)
        self.assertNotRegex(source, r'(?m)^(install|delete)-(dogecoin|blockbook):')

    def test_reconcile_installs_the_cubesigner_signer_between_tso_and_withdrawal_processor(self):
        values = {'values/withdrawal-processor-production.yaml': 'tsoSigners:\n  - uri: http://cubesigner-signer:3000\n'}
        commands = self.expanded_commands('selected', 'chain', targets=['reconcile-proof-services'], files=values)
        releases = [c[c.index('-i') + 1] for c in commands if 'upgrade' in c]
        self.assertLess(releases.index('tso-service'), releases.index('cubesigner-signer'))
        self.assertLess(releases.index('cubesigner-signer'), releases.index('withdrawal-processor'))
        status = [i for i, c in enumerate(commands) if 'status' in c and 'cubesigner-signer' in c]
        self.assertTrue(status)
        self.assertLess(status[0], next(i for i, c in enumerate(commands) if 'upgrade' in c and 'withdrawal-processor' in c))

        commands = self.expanded_commands('selected', 'chain', targets=['reconcile-proof-services'])
        releases = [c[c.index('-i') + 1] for c in commands if 'upgrade' in c]
        self.assertNotIn('cubesigner-signer', releases)
        self.assertIn('withdrawal-processor', releases)

    def test_reconcile_reminds_to_release_the_genesis_hold_only_when_it_is_enabled(self):
        cases = (('"true"', True), ("'true'", True), ('true', True),
                 ('"false" # not "true"', False), (None, False))
        for mode, expected in cases:
            with self.subTest(mode=mode):
                files = {} if mode is None else {
                    'values/l1-interface-production.yaml':
                        f'      # DOGEOS_L1_INTERFACE_SEQUENCER_GENESIS_MODE: "true"\n      DOGEOS_L1_INTERFACE_SEQUENCER_GENESIS_MODE: {mode}\n'}
                result, calls, _ = self.run_with_stubs('reconcile-proof-services', files=files)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(any('upgrade -i proof-coordinator' in call for call in calls))
                self.assertEqual('run make start-l1-sync once' in result.stdout, expected)

    def test_metrics_exporter_is_independently_installable(self):
        commands = self.expanded_commands('selected', 'chain', targets=['install-metrics-exporter'])
        self.assertEqual(len(commands), 1)
        self.assertIn('metrics-exporter', commands[0])
        self.assertIn('values/metrics-exporter-production.yaml', commands[0])

    def test_preinstalls_chart_can_be_validated_locally(self):
        commands = self.expanded_commands('selected', 'chain', {
            'PREINSTALLS_CHART': './charts/preinstalls-deployer',
            'PREINSTALLS_CHART_VERSION': '0.1.2-dogeos',
            'PREINSTALLS_TIMEOUT': '30m',
        }, targets=['install-preinstalls'])
        self.assertEqual(commands, [[
            'helm', '--kube-context', 'selected', 'upgrade', '-i', 'preinstalls',
            './charts/preinstalls-deployer', '-n', 'chain', '--version=0.1.2-dogeos',
            '--timeout', '30m', '--values', 'values/preinstalls-production.yaml',
        ]])

    def test_dstack_install_accepts_chart_and_values_overrides(self):
        commands = self.expanded_commands('selected', 'chain', {
            'DSTACK_CONTROLLER_CHART': './charts/dstack-controller',
            'DSTACK_CONTROLLER_CHART_VERSION': '0.1.2',
            'DSTACK_CONTROLLER_VALUES': 'custom values/dstack.yaml',
        }, targets=['install-dstack-controller'])
        self.assertEqual(commands, [[
            'helm', '--kube-context', 'selected', 'upgrade', '-i', 'dstack-controller',
            './charts/dstack-controller', '-n', 'chain', '--create-namespace',
            '--version', '0.1.2', '--values', 'custom values/dstack.yaml',
        ]])

    def test_capacity_install_uses_helm_initialization_without_cli_callback(self):
        commands = self.expanded_commands('selected', 'chain', targets=['install-capacity-manager'])
        self.assertEqual(len(commands), 3)
        install = commands[-1]
        self.assertEqual(install[:5], ['helm', '--kube-context', 'selected', 'upgrade', '-i'])
        pin = re.search(r'^CAPACITY_MANAGER_CHART_VERSION \?= (\S+)$', MAKEFILE.read_text(), re.M).group(1)
        self.assertIn(f'--version={pin}', install)
        self.assertNotIn('scrollsdk', install)

    def run_with_stubs(self, target, helm='', kubectl='', files=None):
        """Run one target with stubbed helm and kubectl; return the result, calls and kubectl stdin."""
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            for name, body in {'helm': helm, 'kubectl': kubectl}.items():
                tool = root / name
                tool.write_text('#!/bin/sh\nprintf "%s\\n" "' + name + ' $*" >> "$CALL_LOG"\n' + body + 'exit 0\n')
                tool.chmod(0o755)
            for filename, content in (files or {}).items():
                (root / filename).parent.mkdir(parents=True, exist_ok=True)
                (root / filename).write_text(content)
            env = dict(os.environ, PATH=str(root) + ':' + os.environ['PATH'], CALL_LOG=str(root / 'calls'),
                       STDIN_LOG=str(root / 'stdin'))
            result = subprocess.run(['make', '--no-print-directory', '-f', str(MAKEFILE), target,
                                     'KUBE_CONTEXT=selected', 'NAMESPACE=chain'],
                                    cwd=root, env=env, capture_output=True, text=True)
            calls = (root / 'calls').read_text().splitlines() if (root / 'calls').exists() else []
            stdin = (root / 'stdin').read_text() if (root / 'stdin').exists() else ''
            return result, calls, stdin

    def test_monitor_applies_only_the_crds_that_helm_renders_for_enabled_charts(self):
        # Shape of `helm template --include-crds`: CRD files first, each after a
        # "# Source:" comment and possibly holding its own --- separators.
        rendered = '\n'.join([
            '---', '# Source: scroll-monitor/charts/kube-prometheus-stack/charts/crds/crds/crd-servicemonitors.yaml',
            '# https://example.invalid/servicemonitors.yaml', '---',
            'apiVersion: apiextensions.k8s.io/v1', 'kind: CustomResourceDefinition', 'metadata:',
            '  name: servicemonitors.monitoring.coreos.com', 'spec:', '  versions:', '  - name: v1',
            '---', '# Source: scroll-monitor/charts/alloy/charts/crds/crds/monitoring.grafana.com_podlogs.yaml',
            'apiVersion: apiextensions.k8s.io/v1', 'kind: CustomResourceDefinition', 'metadata:',
            '  name: podlogs.monitoring.grafana.com', 'spec:', '  versions:', '  - name: v1alpha2',
            '---', '# Source: scroll-monitor/charts/loki/charts/rollout_operator/charts/crds/crds/two.yaml',
            'kind: CustomResourceDefinition', 'metadata:', '  name: first.example.com',
            '---', 'kind: CustomResourceDefinition', 'metadata:', '  name: second.example.com',
            '---', '# Source: scroll-monitor/charts/kube-prometheus-stack/charts/crds/templates/upgrade/job.yaml',
            'kind: Job', 'metadata:', '  name: crd-upgrade-job',
            '---', '# Source: scroll-monitor/templates/crds-note.yaml',
            'kind: ConfigMap', 'metadata:', '  name: not-a-crd-file', ''])
        helm = 'case "$*" in *" template "*) cat <<\'RENDERED\'\n' + rendered + 'RENDERED\n;; *) exit 1;; esac\n'
        overlay = {'values/scroll-monitor-dstack.yaml': '{}\n'}
        result, calls, applied = self.run_with_stubs('install-scroll-monitor', helm=helm, files=overlay,
                                                     kubectl='cat >> "$STDIN_LOG"\n')
        self.assertNotEqual(result.returncode, 0)  # The stubbed upgrade fails after the CRD step.
        # helm and kubectl run in one pipeline, so either can log its call first.
        self.assertEqual(len(calls), 3, calls)
        render, apply = sorted(calls[:2])
        upgrade = calls[2]
        self.assertTrue(render.startswith('helm --kube-context selected -n chain template scroll-monitor '))
        self.assertIn('--include-crds', render)
        self.assertNotIn('show crds', render)
        self.assertTrue(apply.startswith('kubectl --context selected -n chain apply --server-side --force-conflicts'))
        # The CRDs are rendered with exactly the values and chart version the upgrade uses.
        tail = lambda call: call[call.index('--values'):].split(' --wait')[0].split()
        self.assertEqual(tail(render), tail(upgrade))
        self.assertIn('--values values/scroll-monitor-dstack.yaml', render)
        version = lambda call: re.search(r'--version=(\S+)', call).group(1)
        self.assertEqual(version(render), version(upgrade))
        names = re.findall(r'^  name: (\S+)$', applied, re.M)
        self.assertEqual(names, ['servicemonitors.monitoring.coreos.com', 'podlogs.monitoring.grafana.com',
                                 'first.example.com', 'second.example.com'])
        self.assertNotIn('kind: Job', applied)
        self.assertNotIn('kind: ConfigMap', applied)
        # Every document stays separated, including the two in one file.
        documents = [d for d in applied.split('---\n') if 'kind:' in d]
        self.assertEqual(len(documents), 4)
        self.assertTrue(all(d.count('kind:') == 1 for d in documents))

    def test_capacity_install_requires_the_proof_coordinator_release(self):
        result, calls, _ = self.run_with_stubs('install-capacity-manager',
                                               helm='case "$*" in *"status proof-coordinator"*) exit 1;; esac\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('run make install-proof-coordinator first', result.stderr)
        self.assertEqual(len(calls), 1)

    def test_capacity_install_waits_for_the_withdrawal_processor_then_reports_hook_failures(self):
        result, calls, _ = self.run_with_stubs('install-capacity-manager',
                                               helm='case "$*" in *"upgrade -i capacity-manager"*) exit 1;; esac\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('rollout status statefulset/withdrawal-processor', calls[1])
        self.assertIn('upgrade -i capacity-manager', calls[2])
        self.assertIn('describe job capacity-manager-initialize', calls[3])
        self.assertIn('get events', calls[4])

        result, calls, _ = self.run_with_stubs('install-capacity-manager')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 3)

    def test_eager_install_requires_the_proof_coordinator_release(self):
        contract = {'.data/proof-deployment.json': '{"components": {"eagerMaterializer": {"enabled": true}}}'}
        result, calls, _ = self.run_with_stubs('install-eager-materializer', files=contract,
                                               helm='case "$*" in *"status proof-coordinator"*) exit 1;; esac\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('run make install-proof-coordinator first', result.stderr)
        self.assertEqual(len(calls), 1)

    def test_withdrawal_processor_install_requires_a_ready_cubesigner_signer(self):
        values = {'values/withdrawal-processor-production.yaml': 'tsoSigners:\n  - uri: http://cubesigner-signer:3000\n'}
        result, calls, _ = self.run_with_stubs('install-withdrawal-processor', files=values,
                                               helm='case "$*" in *"status cubesigner-signer"*) exit 1;; esac\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('run make install-cubesigner-signer before the withdrawal processor', result.stderr)
        self.assertEqual(len(calls), 1)

        result, calls, _ = self.run_with_stubs('install-withdrawal-processor', files=values,
                                               kubectl='case "$*" in *"rollout status statefulset/cubesigner-signer"*) exit 1;; esac\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('the CubeSigner signer is not ready', result.stderr)
        self.assertEqual(len(calls), 2)

        result, calls, _ = self.run_with_stubs('install-withdrawal-processor', files=values)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--kube-context selected -n chain status cubesigner-signer', calls[0])
        self.assertIn('--context selected -n chain rollout status statefulset/cubesigner-signer', calls[1])
        self.assertIn('upgrade -i withdrawal-processor', calls[2])

    def test_withdrawal_processor_install_without_the_cubesigner_signer_skips_the_gate(self):
        result, calls, _ = self.run_with_stubs('install-withdrawal-processor')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn('upgrade -i withdrawal-processor', calls[0])

    def run_signer_install(self, activation_exit=0, delivered=False):
        """Run the target with stubbed tools and return its result and calls."""
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            log = root / 'calls'
            exits = {'scrollsdk': 'case "$*" in *verify-activation*) exit "$ACTIVATION_EXIT";; esac\n',
                     'kubectl': 'exit "$SECRETS_EXIT"\n', 'helm': ''}
            for name, body in exits.items():
                tool = root / name
                tool.write_text('#!/bin/sh\nprintf "%s\\n" "' + name + ' $*" >> "$CALL_LOG"\n' + body + 'exit 0\n')
                tool.chmod(0o755)
            env = dict(os.environ, PATH=str(root) + ':' + os.environ['PATH'], CALL_LOG=str(log),
                       ACTIVATION_EXIT=str(activation_exit), SECRETS_EXIT='0' if delivered else '1')
            result = subprocess.run(['make', '--no-print-directory', '-f', str(MAKEFILE),
                                     'install-cubesigner-signer', 'KUBE_CONTEXT=selected', 'NAMESPACE=chain'],
                                    cwd=root, env=env, capture_output=True, text=True)
            return result, log.read_text().splitlines()

    def test_signer_activation_guard_stops_before_helm_and_uses_the_same_inputs(self):
        result, (checked, delivered, verified) = self.run_signer_install(activation_exit=2)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--context selected -n chain get secret cubesigner-signer-env cubesigner-signer-session', checked)
        self.assertIn('prepare-runtime-secrets --dir . --kube-context selected', delivered)
        self.assertIn('verify-activation --dir . --kube-context selected', verified)
        self.assertIn('--namespace chain', delivered)
        self.assertIn('--namespace chain', verified)

        result, calls = self.run_signer_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 4)
        self.assertTrue(calls[0].startswith('kubectl '))
        self.assertTrue(calls[1].startswith('scrollsdk setup cubesigner-policy prepare-runtime-secrets'))
        self.assertTrue(calls[2].startswith('scrollsdk setup cubesigner-policy verify-activation'))
        self.assertTrue(calls[3].startswith('helm --kube-context selected'))
        for call in calls[1:]:
            self.assertIn('values/cubesigner-signer-production.yaml', call)
            self.assertIn('0.1.11', call)

    def test_signer_install_leaves_delivered_secrets_alone(self):
        result, calls = self.run_signer_install(delivered=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([call.split()[0] for call in calls], ['kubectl', 'scrollsdk', 'helm'])
        self.assertIn('verify-activation', calls[1])

    def test_monitor_applies_generated_dstack_overlay_after_base_values(self):
        overlay = 'values/scroll-monitor-dstack.yaml'
        for targets in [['install-scroll-monitor'], ['install-scroll-core']]:
            for present in [False, True]:
                with self.subTest(targets=targets, present=present):
                    commands = self.expanded_commands('selected', 'chain', targets=targets,
                                                      files=[overlay] if present else [])
                    monitor = next(command for command in commands if 'scroll-monitor' in command)
                    values = [monitor[i + 1] for i, arg in enumerate(monitor) if arg == '--values']
                    self.assertEqual(values, ['values/scroll-monitor-production.yaml']
                                     + ([overlay] if present else []))
                    self.assertFalse(any('dstack-controller' in command for command in commands))

    def test_monitor_accepts_an_explicit_overlay_or_disables_auto_loading(self):
        for overlay in ['custom values/dstack.yaml', '']:
            commands = self.expanded_commands('selected', 'chain', {
                'SCROLL_MONITOR_DSTACK_VALUES': overlay,
            }, targets=['install-scroll-monitor'], files=['values/scroll-monitor-dstack.yaml'])
            crds, monitor = commands
            self.assertEqual(crds[:7], ['helm', '--kube-context', 'selected', '-n', 'chain', 'template', 'scroll-monitor'])
            self.assertIn('--server-side', crds)
            expected = ['values/scroll-monitor-production.yaml'] + ([overlay] if overlay else [])
            for command in (crds, monitor):
                values = [command[i + 1] for i, arg in enumerate(command) if arg == '--values']
                self.assertEqual(values, expected)

    def test_fresh_genesis_does_not_require_unshipped_upgrade_files(self):
        commands = self.expanded_commands('', 'default')
        self.assertFalse(any('normalize-reth-genesis' in arg
                             for command in commands for arg in command))

    def test_reviewed_upgrade_can_explicitly_supply_both_normalizer_files(self):
        commands = self.expanded_commands('', 'default', {
            'L2_RETH_GENESIS_NORMALIZER_VALUES': 'upgrade/normalizer.yaml',
            'L2_RETH_GENESIS_NORMALIZER_SCRIPT': 'upgrade/normalize.sh',
        })
        reth = [command for command in commands
                if any(arg.startswith('l2-reth-') for arg in command)
                and 'upgrade' in command]
        self.assertTrue(reth)
        for command in reth:
            self.assertIn('upgrade/normalizer.yaml', command)
            self.assertIn('configMaps.reth-genesis-normalizer.data.normalize-reth-genesis=upgrade/normalize.sh', command)


if __name__ == '__main__':
    unittest.main()
