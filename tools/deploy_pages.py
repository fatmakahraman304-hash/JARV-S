"""Publish the uploaded Pages artifact through GitHub's public REST API.

Run only in the Pages workflow. Tokens and OIDC responses are never logged.
The runner artifact service can disagree with REST metadata; use the verified
REST artifact ID for both lookup and deployment instead of mixing the two.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


FAILURES = {'deployment_failed', 'deployment_content_failed',
            'deployment_cancelled', 'deployment_lost'}


def request_json(url, token, method='GET', payload=None):
    headers = {'Authorization': 'Bearer ' + token,
               'Accept': 'application/vnd.github+json', 'Cache-Control': 'no-cache',
               'User-Agent': 'FRIDAY-Pages-deployment'}
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload).encode('utf-8')
    with urlopen(Request(url, data=body, headers=headers, method=method), timeout=30) as response:
        return json.load(response)


def retryable(error):
    return not isinstance(error, HTTPError) or error.code == 429 or error.code >= 500


def deploy(env=None, request=request_json, sleep=time.sleep, clock=time.monotonic):
    env = os.environ if env is None else env
    token = env['GH_TOKEN']
    base = env.get('GITHUB_API_URL', 'https://api.github.com').rstrip('/')
    repo = base + '/repos/' + env['GITHUB_REPOSITORY']
    artifacts_url = repo + '/actions/runs/' + env['GITHUB_RUN_ID'] + '/artifacts?per_page=100'
    artifact = None
    for attempt in range(12):
        try:
            matches = [a for a in request(artifacts_url, token).get('artifacts', [])
                       if a['name'] == env['PAGES_ARTIFACT'] and not a.get('expired')]
        except (HTTPError, URLError) as error:
            if not retryable(error) or attempt == 11:
                raise
            matches = []
        if len(matches) > 1:
            raise RuntimeError('Multiple Pages artifacts have the requested name.')
        if matches:
            artifact = matches[0]
            break
        if attempt != 11:
            sleep(5)
    if artifact is None:
        raise RuntimeError('Pages artifact did not become visible; deployment was not started.')

    oidc = request(env['ACTIONS_ID_TOKEN_REQUEST_URL'], env['ACTIONS_ID_TOKEN_REQUEST_TOKEN']).get('value')
    if not oidc:
        raise RuntimeError('GitHub did not return an OIDC token; deployment was not started.')
    # Do not retry this mutation: an interrupted response can have an unknown outcome.
    created = request(repo + '/pages/deployments', token, 'POST', {
        'artifact_id': artifact['id'], 'pages_build_version': env['GITHUB_SHA'], 'oidc_token': oidc,
    })
    deployment_id = created.get('id') or env['GITHUB_SHA']
    status_url = repo + '/pages/deployments/' + quote(str(deployment_id), safe='')
    print('Pages deployment created; waiting for its final status.', flush=True)
    deadline, errors = clock() + 600, 0
    while clock() < deadline:
        sleep(5)
        try:
            state = request(status_url, token).get('status')
        except (HTTPError, URLError) as error:
            if not retryable(error) and not (isinstance(error, HTTPError) and error.code == 404):
                raise
            errors += 1
            if errors < 10:
                continue
            break
        print('Pages status: ' + str(state), flush=True)
        if state == 'succeed':
            page_url = created.get('page_url') or request(repo + '/pages', token)['html_url']
            with Path(env['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
                output.write('page_url=' + page_url + '\n')
            return page_url
        if state in FAILURES:
            raise RuntimeError('Pages reported ' + state + '.')
    try:
        request(status_url + '/cancel', token, 'POST', {})
    except (HTTPError, URLError):
        print('Could not confirm cancellation of the pending Pages deployment.', flush=True)
    raise RuntimeError('Pages did not confirm success within the polling limit.')


if __name__ == '__main__':
    try:
        deploy()
    except HTTPError as error:
        raise SystemExit('Pages API failed with HTTP ' + str(error.code)) from None
    except (URLError, RuntimeError, KeyError) as error:
        # Do not dump request objects, payloads, headers or OIDC responses.
        raise SystemExit('Pages deployment failed: ' + str(error)) from None
