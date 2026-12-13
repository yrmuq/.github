"""Reproduce the reserved version tree in a read-only Actions job."""
import os
from assets import api
from project import git, read, require
from release import VERSION, draft_state, update


def check():
    commit=os.environ['GITHUB_SHA']
    rid=int(os.environ['RID'])
    record=api('releases/'+str(rid))
    state=draft_state(record)
    require(record['draft'] and state and state['id']==rid and
            state['ref']==os.environ['GITHUB_REF_NAME'] and
            state['commit']==commit==record['target_commitish'] and
            VERSION.fullmatch(state['tag']),'Unverified reservation')
    require(git('rev-parse','HEAD')==commit and git('show','-s','--format=%P',commit)==state['source'],
            'Version parent mismatch')
    git('switch','--detach',state['source'])
    git('config','user.name','github-actions[bot]')
    git('config','user.email','41898282+github-actions[bot]@users.noreply.github.com')
    update(read(),state['tag'][1:])
    require(git('rev-parse','HEAD^{tree}')==git('rev-parse',commit+'^{tree}'),'Unexpected changes')


if __name__=='__main__':
    check()
