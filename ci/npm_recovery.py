"""Recover only the original npm archive of the latest verified GitHub release."""
import json
import os
from pathlib import Path
import re

from assets import api, digests, repo
from project import ROOT, changed, git, output, read, require
from release import VERSION


def verify(project, run_id, state):
    require(project['profile'] == 'library' and project['ecosystem'] == 'npm', 'CI-NPM-001: Expected npm library')
    require(re.fullmatch('[1-9][0-9]*', run_id) and state['run'] == run_id and state['schema'] == 1,
            'CI-NPM-002: Invalid original release run')
    run = api('actions/runs/' + run_id)
    require(run['repository']['full_name'] == repo and run['path'] == '.github/workflows/release.yml'
            and run['head_branch'] == 'main' and run['event'] in ('workflow_dispatch', 'schedule')
            and run['conclusion'] == 'success' and run['head_sha'] == state['source'],
            'CI-NPM-003: Expected a successful release from main')
    live = api('releases/latest')
    tag, commit = state['tag'], state['commit']
    require(VERSION.fullmatch(tag) and tag == live['tag_name'] and live['id'] == state['id']
            and not live['draft'] and not live['prerelease'] and live['target_commitish'] == commit
            and digests(live) == state['assets'] and state['assets'], 'CI-NPM-004: Published release changed')
    require(git('rev-parse', 'refs/tags/' + tag + '^{commit}') == commit
            and git('rev-parse', commit + '^') == state['source']
            and git('rev-parse', 'HEAD') == api('git/ref/heads/main')['object']['sha']
            and git('merge-base', commit, 'HEAD') == commit and not changed(commit, 'HEAD'),
            'CI-NPM-005: Release source or main changed')
    artifacts = api(f'actions/runs/{run_id}/artifacts?name=npm-package')['artifacts']
    require(len(artifacts) == 1 and artifacts[0]['name'] == 'npm-package'
            and not artifacts[0]['expired'] and artifacts[0]['workflow_run']['head_sha'] == state['source']
            and re.fullmatch('sha256:[0-9a-f]{64}', artifacts[0]['digest']), 'CI-NPM-006: Missing original npm package')
    return dict(tag=tag, commit=commit, artifact=artifacts[0]['id'],
                revision=git('-C', str(ROOT), 'rev-parse', 'HEAD'))


if __name__ == '__main__':
    record = Path(os.environ['RUNNER_TEMP'], 'original', 'transaction.json')
    output(**verify(read(), os.environ['ORIGINAL_RUN'], json.loads(record.read_text())))
