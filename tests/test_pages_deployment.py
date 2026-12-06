"""Pages acceptance uses REST artifact IDs and never confuses pending with success."""
import contextlib
import io
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

from tools.deploy_pages import deploy


class PagesDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name) / 'output'
        self.env = {'GH_TOKEN': 'private-github-token', 'GITHUB_REPOSITORY': 'owner/repo',
                    'GITHUB_RUN_ID': '123', 'GITHUB_SHA': 'abc123', 'PAGES_ARTIFACT': 'pages-123-2',
                    'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://oidc.invalid/token',
                    'ACTIONS_ID_TOKEN_REQUEST_TOKEN': 'private-oidc-request',
                    'GITHUB_OUTPUT': str(self.output)}
        self.artifact = {'id': 42, 'name': self.env['PAGES_ARTIFACT'], 'expired': False}
        self.created = {'id': 'deployment-1', 'page_url': 'https://owner.github.io/repo/'}
        self.prefix = [{'artifacts': [self.artifact]}, {'value': 'private-oidc-value'}, self.created]

    def run_deploy(self, responses, clock=lambda: 0):
        request = Mock(side_effect=responses)
        sleep = Mock()
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            result = deploy(self.env, request=request, sleep=sleep, clock=clock)
        for secret in ['private-github-token', 'private-oidc-request', 'private-oidc-value']:
            self.assertNotIn(secret, log.getvalue())
        return result, request, sleep

    def test_delayed_artifact_pending_then_succeed_uses_verified_id(self):
        result, request, sleep = self.run_deploy([
            {'artifacts': []}, *self.prefix, {'status': 'queued'}, {'status': 'succeed'}])
        self.assertEqual(result, self.created['page_url'])
        mutations = [c for c in request.call_args_list if len(c.args) > 2 and c.args[2] == 'POST']
        self.assertEqual(len(mutations), 1)
        self.assertEqual(mutations[0].args[3], {'artifact_id': 42, 'pages_build_version': 'abc123',
                                               'oidc_token': 'private-oidc-value'})
        self.assertIn('page_url=https://owner.github.io/repo/', self.output.read_text())
        self.assertEqual(sleep.call_count, 3)

    def test_missing_or_expired_artifact_never_creates_deployment(self):
        self.artifact['expired'] = True
        request = Mock(return_value={'artifacts': [self.artifact]})
        with self.assertRaisesRegex(RuntimeError, 'did not become visible'):
            deploy(self.env, request=request, sleep=Mock(), clock=lambda: 0)
        self.assertEqual(request.call_count, 12)
        self.assertFalse(self.output.exists())

    def test_create_response_interrupted_is_not_submitted_twice(self):
        request = Mock(side_effect=self.prefix[:2] + [URLError('response interrupted')])
        with self.assertRaises(URLError):
            deploy(self.env, request=request, sleep=Mock(), clock=lambda: 0)
        self.assertEqual(request.call_count, 3)
        self.assertFalse(self.output.exists())

    def test_terminal_failure_does_not_write_success(self):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, 'deployment_failed'):
            deploy(self.env, request=Mock(side_effect=self.prefix + [{'status': 'deployment_failed'}]),
                   sleep=Mock(), clock=lambda: 0)
        self.assertFalse(self.output.exists())

    def test_status_not_yet_visible_and_server_error_can_recover(self):
        errors = [HTTPError('https://api.invalid', 404, 'not ready', {}, None),
                  HTTPError('https://api.invalid', 503, 'unavailable', {}, None)]
        result, _, _ = self.run_deploy(self.prefix + errors + [{'status': 'succeed'}])
        self.assertEqual(result, self.created['page_url'])

    def test_poll_timeout_cancels_pending_deployment_without_success(self):
        request = Mock(side_effect=self.prefix + [{}])
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, 'polling limit'):
            deploy(self.env, request=request, sleep=Mock(), clock=Mock(side_effect=[0, 601]))
        self.assertTrue(request.call_args.args[0].endswith('/deployment-1/cancel'))
        self.assertEqual(request.call_args.args[2], 'POST')
        self.assertFalse(self.output.exists())


if __name__ == '__main__':
    unittest.main()
