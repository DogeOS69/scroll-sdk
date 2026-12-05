"""Render both backends and evaluate the pending queue rules with promtool."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml
from test_monitoring_templates import CHART, render, resource, grafana_rules
from test_withdrawal_bound import END, WP, backlog, series

NAMES = {'PendingDepositHeadroomLow', 'PendingDepositCapReached', 'PendingWithdrawalsAboveWarnLevel',
         'PendingQueueSizesUnobserved', 'WithdrawalBacklogAboveDALimit'}
PROTOCOL = 'withdrawal_processor_protocol_'
DEPOSITS = PROTOCOL + 'state_pending_deposit_count'
HEADROOM = PROTOCOL + 'state_pending_deposit_cap_headroom'
CAP = PROTOCOL + 'pending_deposit_cap'
WITHDRAWALS = PROTOCOL + 'state_unfulfilled_withdrawal_count'
WARN = PROTOCOL + 'pending_withdrawal_warn_count'
CAP_VALUE = 50000  # dogeos_protocol::MAX_PENDING_DEPOSITS
WARN_VALUE = 4500  # the withdrawal-processor's default pending_withdrawal_warn_count


def rules(backend='prometheus', *args):
    flags = ['--set', 'alerting.backend=' + backend]
    if backend == 'prometheus':
        flags += ['--set', 'kube-prometheus-stack.alertmanager.alertmanagerSpec.useExistingSecret=true',
                  '--set', 'kube-prometheus-stack.alertmanager.alertmanagerSpec.configSecret=scroll-monitor-alertmanager-config']
    docs = render(*flags, *args)
    if backend == 'grafana':
        return {k: v for k, v in grafana_rules(docs).items() if k in NAMES}
    groups = resource(docs, 'PrometheusRule', 'scroll-monitor-dogeos')['spec']['groups']
    return {r['alert']: r for g in groups for r in g['rules'] if r.get('alert') in NAMES}


def queues(deposits=f'0x{END}', withdrawals=f'0x{END}', valid=f'1x{END}', timestamp=f'0+60x{END}',
           headroom=None, limits=True):
    """A withdrawal-processor exporting the queue sizes from its replay snapshot."""
    inputs = [series(PROTOCOL + 'snapshot_valid', {**WP, 'source': 'replay'}, valid),
              series(PROTOCOL + 'snapshot_timestamp_seconds', {**WP, 'source': 'replay'}, timestamp),
              series('up', WP, f'1x{END}')]
    if deposits is not None:
        inputs.append(series(DEPOSITS, WP, deposits))
    if headroom is not None:
        inputs.append(series(HEADROOM, WP, headroom))
    if withdrawals is not None:
        inputs.append(series(WITHDRAWALS, WP, withdrawals))
    if limits:
        inputs += [series(CAP, WP, f'{CAP_VALUE}x{END}'), series(WARN, WP, f'{WARN_VALUE}x{END}')]
    return inputs


class PendingQueueTests(unittest.TestCase):
    def test_shared_backends_and_thresholds(self):
        prom = rules()
        grafana = rules('grafana')
        self.assertEqual(set(prom), NAMES)
        for name in NAMES:
            for field in ('expr', 'labels', 'annotations'):
                self.assertEqual(prom[name][field], grafana[name][field], name)
            self.assertEqual(prom[name].get('for', '0s'), grafana[name].get('for', '0s'), name)
            self.assertNotIn('__', prom[name]['expr'], name)
        self.assertIn('(1 - 0.2) *', prom['PendingDepositHeadroomLow']['expr'])
        self.assertIn('less than 0.2 of', prom['PendingDepositHeadroomLow']['annotations']['description'])
        # Five minutes of freshness, as core documents for the replay sizes.
        for name in ('PendingDepositHeadroomLow', 'PendingDepositCapReached', 'PendingWithdrawalsAboveWarnLevel'):
            self.assertIn('source="replay"', prom[name]['expr'], name)
            self.assertIn('< 300', prom[name]['expr'], name)
        self.assertIn('unless on (namespace, job, instance) ' + WARN, prom['WithdrawalBacklogAboveDALimit']['expr'])
        custom = rules('prometheus', '--set-json', 'pendingQueueAlerts={"depositHeadroomFraction":0.5}')
        self.assertIn('(1 - 0.5) *', custom['PendingDepositHeadroomLow']['expr'])
        self.assertFalse(rules('prometheus', '--set', 'serviceAlerts.enabled=false'))

    def test_rejects_fractions_that_cannot_work(self):
        for flags in (('--set', 'pendingQueueAlerts.depositHeadroomFraction=0'),
                      ('--set', 'pendingQueueAlerts.depositHeadroomFraction=1'),
                      ('--set', 'pendingQueueAlerts.depositHeadroomFraction=-0.1'),
                      ('--set-string', 'pendingQueueAlerts.depositHeadroomFraction=0.2'),
                      ('--set', 'pendingQueueAlerts.depositHeadroomFraction=null')):
            with self.subTest(flags=flags):
                failed = subprocess.run(['helm', 'template', 'scroll-monitor', str(CHART), '--namespace', 'monitoring', *flags],
                                        capture_output=True, text=True)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn('pendingQueueAlerts', failed.stderr)

    @unittest.skipUnless(os.environ.get('SCROLL_STATUS_RUNTIME_TEST') == '1', 'requires Docker/promtool')
    def test_real_promql_limits_freshness_and_older_images(self):
        shipped = rules()
        cases = []

        def check(name, inputs, firing):
            """firing maps an alert to {minute: whether it fires}. Unlisted alerts stay quiet."""
            minutes = sorted({m for expected in firing.values() for m in expected})
            expected = {alert: firing.get(alert, dict.fromkeys(minutes, False)) for alert in sorted(NAMES)}
            cases.append({'name': name, 'interval': '1m', 'input_series': inputs, 'promql_expr_test': [
                {'expr': f'count(ALERTS{{alertname="{alert}",alertstate="firing"}}) or vector(0)',
                 'eval_time': f'{minute}m', 'exp_samples': [{'labels': '{}', 'value': int(fires)}]}
                for alert, at in expected.items() for minute, fires in at.items()]})

        low, full, withdrawals, unobserved = ('PendingDepositHeadroomLow', 'PendingDepositCapReached',
                                              'PendingWithdrawalsAboveWarnLevel', 'PendingQueueSizesUnobserved')
        da_limit = 'WithdrawalBacklogAboveDALimit'
        check('healthy queues are quiet', queues('100x200', '50x200'), {low: {30: False}, full: {30: False}})
        check('deposits past 80% of the cap warn after ten minutes', queues(f'40001x{END}'),
              {low: {9: False, 11: True}, full: {11: False}})
        check('deposits at 80% of the cap are quiet', queues(f'40000x{END}'), {low: {30: False}})
        check('deposits at the cap page and warn', queues(f'{CAP_VALUE}x{END}', headroom=f'0x{END}'),
              {low: {11: True}, full: {9: False, 11: True}})
        # An empty replay state publishes a zero headroom with a zero count.
        check('an empty replay state is not a full queue', queues(f'0x{END}', headroom=f'0x{END}'),
              {low: {30: False}, full: {30: False}})
        check('withdrawals above the warn level page', queues(withdrawals=f'4501x{END}'),
              {withdrawals: {9: False, 11: True}})
        check('withdrawals at the warn level are normal', queues(withdrawals=f'4500x{END}'), {withdrawals: {30: False}})
        check('an invalid replay snapshot proves nothing',
              queues(f'{CAP_VALUE}x{END}', f'9999x{END}', valid=f'0x{END}'), {full: {30: False}, withdrawals: {30: False}})
        # A failed refresh keeps the last sizes and their success timestamp.
        check('stale sizes prove nothing', queues(f'{CAP_VALUE}x{END}', f'9999x{END}', timestamp=f'0x{END}'),
              {full: {30: False}, withdrawals: {30: False}})
        check('a queue that drains resolves', queues(f'{CAP_VALUE}x30 100x170'),
              {low: {11: True, 32: False}, full: {11: True, 32: False}})
        check('limits without sizes are unobserved', queues(None, None), {unobserved: {9: False, 11: True}})
        check('limits without the deposit size are unobserved', queues(None), {unobserved: {11: True}})
        check('an older image without limits is quiet', queues(None, None, limits=False), {unobserved: {30: False}})

        # The configured warn level supersedes the literal DA limit; older images keep it.
        check('the DA limit rule pages for an older image', backlog(f'4501x{END}'), {da_limit: {11: True}})
        check('the warn level takes over from the DA limit rule',
              backlog(f'4501x{END}')[:3] + queues(withdrawals=f'4501x{END}'),
              {da_limit: {11: False}, withdrawals: {11: True}})

        with tempfile.TemporaryDirectory(prefix='pending-queues-promql-') as directory:
            root = Path(directory)
            root.chmod(0o755)
            (root/'rules.yaml').write_text(yaml.safe_dump({'groups': [{'name': 'queues', 'rules': list(shipped.values())}]}))
            (root/'tests.yaml').write_text(yaml.safe_dump({'rule_files': ['rules.yaml'], 'evaluation_interval': '1m', 'tests': cases}))
            (root/'rules.yaml').chmod(0o644)
            (root/'tests.yaml').chmod(0o644)
            subprocess.run(['docker', 'run', '--rm', '--network=none', '--entrypoint', 'promtool',
                            '-v', f'{root}:/work:ro', 'prom/prometheus:v3.16.0',
                            'test', 'rules', '/work/tests.yaml'], check=True)


if __name__ == '__main__':
    unittest.main()
