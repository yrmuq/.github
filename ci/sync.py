import sys
from project import changed, git, read

main='origin/main'
if not changed(sys.argv[1],'HEAD') or not changed(main,'HEAD'):
    sys.exit(3)
p=read()
if git('log','-1','--format=%s',main).startswith('Version '):
    if set(git('diff','--name-only',main+'^',main,'--','.',':(exclude,icase,glob)**/*.env*').splitlines()) <= set(p['versions']):
        sys.exit(3)
