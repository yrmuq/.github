#!/bin/bash
# Keep public update URLs intact for remotes hosted below the Pages root.
set -euo pipefail
suffix=$(yq -r '.desktop.pages_path // ""' .github/project.yml)
if [[ -n "$suffix" ]]; then
    [[ "$suffix" =~ ^[a-zA-Z0-9_-]+(/[a-zA-Z0-9_-]+)*$ ]]
    url=$(yq -r '.desktop.url' .github/project.yml)
    [[ "$url" == */"$suffix"/ ]]
fi
case "$1" in
    stage)
        if [[ -z "$suffix" ]]; then
            mv flatpak-repo public-site
        else
            mkdir -p "public-site/$(dirname "$suffix")"
            mv flatpak-repo "public-site/$suffix"
            cp signed/*.flatpakref public-site/
        fi
        ;;
    extract)
        mkdir checked-site
        tar xf pages/artifact.tar -C checked-site
        mv "checked-site/${suffix:-.}"/* flatpak-repo/
        ;;
    *) exit 1 ;;
esac
