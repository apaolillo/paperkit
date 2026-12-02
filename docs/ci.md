# Continuous integration

A paper repository can hold itself to its own checks: `paperkit build
--strict` exits 1 on an error, a warning, a skipped check or a page-limit
overrun, so a pipeline that runs it fails when the paper stops being
submittable. How to run it depends on whether the CI job can start
containers.

## One job, where Docker is available

On a runner that has Docker (a GitHub-hosted `ubuntu-latest` runner, for
one), a job is what you type on your machine:

```yaml
# .github/workflows/paper.yml
jobs:
  paper:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - run: pipx install paperkit==0.3.0
      - run: paperkit build --strict
      - uses: actions/upload-artifact@v7
        if: always()
        with:
          name: paper
          path: out/*/*.pdf
```

paperkit builds the image, then the paper inside it. The image is rebuilt
on every run unless the runner keeps its Docker layer cache, which for a
pinned TeX Live costs minutes each time. This is how paperkit's own
`fixtures` workflow builds its example papers.

## Two stages: build the image, then build in it

Where a job runs inside a container image of your choosing (GitLab CI, most
self-hosted runners), the faster arrangement is two jobs. The first builds
the project's image with `paperkit image` and pushes it to a registry the
runner can reach; the second runs *in* that image and builds the paper with
`--no-docker`, since it is already where the tools are.

`paperkit image` builds the image described by `.paperkit.toml` and stops:
no container is started, nothing is compiled. With `-q` its standard output
is the image tag and nothing else, so it composes with `docker tag`. Tagging
for a registry and pushing are the pipeline's business, not paperkit's.

```yaml
# .gitlab-ci.yml
stages:
  - image
  - paper

variables:
  REGISTRY: "localhost:5000"          # a registry the runner can push to and pull from
  PAPERKIT_VERSION: "0.3.0"           # pinned: it decides what goes into the image

# Build the image described by .paperkit.toml and push it.
build-image:
  stage: image
  image: docker:latest                # needs the runner's Docker daemon
  script:
    - apk add --no-cache python3 py3-pip
    - pip install --break-system-packages "paperkit==${PAPERKIT_VERSION}"
    - IMAGE="$(paperkit image -q)"    # [docker] image_name
    - docker tag "${IMAGE}" "${REGISTRY}/${IMAGE}:latest"
    - docker push "${REGISTRY}/${IMAGE}:latest"

# Build the paper inside that image and keep the PDF.
build-paper:
  stage: paper
  image: "${REGISTRY}/my-paper-builder:latest"   # [docker] image_name, spelled out
  script:
    # The image has no git: hand paperkit the commit's date.
    - export SOURCE_DATE_EPOCH="$(date -d "${CI_COMMIT_TIMESTAMP}" +%s)"
    - paperkit build --no-docker --strict
  artifacts:
    when: always
    paths:
      - out/*/*.pdf
      - out/*/*.log
    expire_in: 30 days
```

Three things to know about it.

**The image job is cheap when nothing changed.** Docker reuses every layer
whose inputs are the same, and the inputs are the `.paperkit.toml` tables
(`[docker]`, `[texlive]` or `[typst]`, `[plots]` with its requirements
file) and the paperkit version. A commit that only touches the text
rebuilds nothing. `paperkit image --no-cache` rebuilds every layer and
`--pull` fetches the newest base image, for a scheduled job that proves the
image can still be built from scratch. `paperkit image --dockerfile` prints
the Dockerfile without building, to see what a change to the configuration
would do.

**The paperkit in the image is the one that built it.** A paperkit installed
from PyPI installs the same version in the image, so the two jobs agree.
Pin that version in the pipeline: it is part of what the image contains.

**The build job has no git, so it needs the timestamp.** With `[build]
source_date_epoch = "git"`, the default, paperkit dates the PDF from the
last commit. Inside the image there is no git to ask, and without help the
build would use the current time: a different PDF on every run. Export
`SOURCE_DATE_EPOCH`, which paperkit prefers over the configuration; the
line above derives it from GitLab's `CI_COMMIT_TIMESTAMP`, and a commit then
always builds to the same bytes. If the export is forgotten, the report
gains a `Source date` warning, and `--strict` fails on it rather than
letting an unreproducible PDF through. A fixed `source_date_epoch` in the
configuration (an epoch or a date) needs none of this.

A project with `[plots]` can add `paperkit plot --check --no-docker` to the
second job, or set `[checks] plots = true` and let the build do it: the plot
environment is a layer of the same image.
