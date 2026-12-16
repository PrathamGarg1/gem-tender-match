#!/usr/bin/env bash
# These jobs only need signed Ubuntu packages. An unrelated preinstalled
# repository returning HTTP 403 should not prevent the test tools installing.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux ]]
sources=/etc/apt/sources.list.d/ubuntu.sources
if [[ -s "$sources" ]]; then
  printf 'Dir::Etc::sourcelist "%s";\nDir::Etc::sourceparts "-";\n' "$sources" |
    sudo tee /etc/apt/apt.conf.d/99onbusiness-ci >/dev/null
fi
