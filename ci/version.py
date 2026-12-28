"""Reproduce the reserved version tree in a read-only Actions job."""
import os
import re
from project import git, read, require
from release import VERSION, reservation_at, update


def check():
    # The publisher checks the private draft and dispatches this job on its reservation tag.
    commit=os.environ['GITHUB_SHA']
    ref=os.environ['GITHUB_REF_NAME']
    require(os.environ['GITHUB_EVENT_NAME']=='workflow_dispatch' and
            os.environ['GITHUB_ACTOR']=='github-actions[bot]' and
            os.environ['GITHUB_REF_TYPE']=='tag' and int(os.environ['RID'])>0,
            'CI-VERSION-001: Expected the release publisher')
    match=re.fullmatch(r'reserved/(major|minor|patch|weekly)/([0-9a-f]{40})/([^/]+)',ref)
    require(match and VERSION.fullmatch(match[3]),'CI-VERSION-002: Invalid reservation tag')
    _,source,tag=match.groups()
    require(git('tag','-l',ref)==ref and git('rev-parse','refs/tags/'+ref)==commit==git('rev-parse','HEAD') and
            not git('tag','-l',tag),'CI-VERSION-003: Unverified reservation')
    require(git('show','-s','--format=%P',commit)==source==git('rev-parse','origin/main'),
            'CI-VERSION-004: Version parent mismatch')
    git('switch','--detach',source)
    git('config','user.name','github-actions[bot]')
    git('config','user.email','41898282+github-actions[bot]@users.noreply.github.com')
    state = reservation_at(commit)
    if state:
        require(state['ref'] == ref, 'CI-VERSION-003: Mismatched reservation record')
    update(read(), tag[1:], state)
    require(git('rev-parse','HEAD^{tree}')==git('rev-parse',commit+'^{tree}'),'CI-VERSION-005: Unexpected changes')


if __name__=='__main__':
    check()
