#!/bin/sh
# Qualify the external tools paperkit relies on: run the suite under
# qualification/ against the real tools. See qualification/README.md.
#
#   ./scripts/qualify.sh --docker                     the pinned versions, in paperkit's image
#   ./scripts/qualify.sh --docker --bibtex-tidy 1.16.0   a candidate version, same image
#   ./scripts/qualify.sh --docker --bibtex-tidy latest   whatever upstream released last
#   ./scripts/qualify.sh                              the tools installed on this host
#
# REGENERATE=1 rewrites the golden files from what the tool under test
# produces; review the diff before committing it.
# PAPERKIT=/path/to/paperkit selects the paperkit that builds the image.
set -e

root_dir=$(readlink -e "$(dirname "$0")/..")
paperkit_bin=${PAPERKIT:-paperkit}
case "${paperkit_bin}" in
    */*) paperkit_bin=$(readlink -e "${paperkit_bin}") ;;
esac
in_docker=""
bibtex_tidy=""
while [ $# -gt 0 ]; do
    case "$1" in
        --docker) in_docker=1 ;;
        --bibtex-tidy)
            bibtex_tidy=$2
            shift
            ;;
        *)
            echo "usage: $(basename "$0") [--docker] [--bibtex-tidy VERSION|latest]" >&2
            exit 2
            ;;
    esac
    shift
done

suite="python3 -m unittest discover -s qualification -t . -v"

if [ -z "${in_docker}" ]; then
    if [ -n "${bibtex_tidy}" ]; then
        echo "--bibtex-tidy installs a version in the image; it needs --docker" >&2
        exit 2
    fi
    cd "${root_dir}"
    # No terminal on stdin: the suite states what holds in a CI job.
    exec ${suite} </dev/null
fi

image=$(cd "${root_dir}/qualification/image" && "${paperkit_bin}" image -q)

# A candidate version replaces the pinned one inside a throwaway container,
# as root; the image itself is not changed.
setup=":"
if [ -n "${bibtex_tidy}" ]; then
    setup="npm install -g --silent bibtex-tidy@${bibtex_tidy} >/dev/null 2>&1"
    setup="${setup} && export QUALIFY_BIBTEX_TIDY=\$(bibtex-tidy --version | sed 's/^v//')"
    setup="${setup} && echo \"qualifying bibtex-tidy \${QUALIFY_BIBTEX_TIDY}\""
fi

# No --tty and no --interactive: no terminal, as in a CI job. The golden
# files are written back only under REGENERATE=1, hence the writable mount.
exec docker run --rm \
    --volume "${root_dir}:/repo" --workdir /repo \
    --env REGENERATE="${REGENERATE:-}" --env PYTHONDONTWRITEBYTECODE=1 \
    "${image}" sh -c "${setup} && ${suite}"
