# hardened-ci

[![Test](https://github.com/jbsky/hardened-ci/actions/workflows/test.yml/badge.svg)](https://github.com/jbsky/hardened-ci/actions/workflows/test.yml)
[![Lint](https://github.com/jbsky/hardened-ci/actions/workflows/lint.yml/badge.svg)](https://github.com/jbsky/hardened-ci/actions/workflows/lint.yml)

Shared CI building blocks for the `jbsky/*-hardened` container images: bind9,
haproxy, nginx, php-fpm, squid (+ c-icap, clamav), suricata, traefik,
uptime-kuma and varnish.

Each of those repositories used to carry its own copy of the same ~1,200 lines
of GitHub Actions and of six shared scripts, kept in sync by hand. This
repository holds them once:

| Kind | Shares | Used for |
|---|---|---|
| Reusable workflows (`on: workflow_call`) | whole jobs | `build-push`, `base-watch`, `cve-watch`, `python-watch`, `registry-cleanup`, `security-audit` |
| Composite actions (`action.yml`) | steps + their scripts (via `github.action_path`) | `versions` (check + build-args), `manifest` (rebuild the image, then check or regenerate `image.manifest`), `tools` (the shared scripts at the pinned ref) |

## Every fix ships its automation

A CI or audit anomaly is never fixed once, by hand. The change that fixes it
also ships what will detect or resolve it unattended next time, in this order
of preference:

1. a **preventive gate**: the job fails and nothing is promoted;
2. a **catch-up job**: it commits the fix and dispatches `build-push`;
3. an **automatic issue**, when the decision has to stay human.

A fix without one of these three is not finished, and the automation is tested
like any other building block: a fixture under `tests/` that is seen failing
before the fix. Examples already in place: `base-watch` (digests),
`cve-watch` with the Alpine rebuild, the immutable `<version>.<revision>` gate.

## The pipeline of an image repository

What every `*-hardened` repository runs. The whole `build-push` pipeline and
the weekly audit are reusable workflows of this repository (highlighted); an
image repository keeps only its triggers and one description file,
`.github/hardened-ci.json`. The upstream version watch stays local, because its
logic is per upstream (`version-watch.yml`; `version-check.yml` in
squid-hardened; none in haproxy-hardened).

```mermaid
flowchart LR
  subgraph BP["build-push.yml -- push to main, tag v*, pull request"]
    direction LR
    lint["lint<br/>hadolint, ShellCheck, gofmt/vet/test<br/>versions --check"]
    build["build (amd64)<br/>versions -> build-args<br/>prep scanned (Trivy, SBOM)<br/>push by digest / PR: tarball"]
    arm["build-arm64<br/>native ubuntu-24.04-arm runner<br/>versions -> build-args, push by digest"]
    test["test<br/>pull the digest, healthy,<br/>version assert, manifest,<br/>closure, smoke tests"]
    rev["revision<br/>&lt;version&gt;.&lt;revision&gt;<br/>already published? skip"]
    promote["promote<br/>tags on the TESTED digest<br/>cosign sign, SBOM attest"]
    readme["update-readme"]
    cleanup["cleanup<br/>(prune old tags)"]
    release["release (tags v*)"]
    notify["notify<br/>issue on failure"]
    lint --> build --> test --> promote
    lint --> arm --> promote
    rev --> promote
    promote --> readme
    promote --> cleanup
    promote --> release
    rev --> release
    readme & cleanup & release -.-> notify
  end
  subgraph SCHED["scheduled"]
    direction TB
    cve["cve-watch.yml (daily)<br/>verify SBOM attestation on :latest,<br/>Trivy, one 'cve' issue per image"]
    audit["security-audit.yml (weekly)<br/>main is published? Trivy, Grype,<br/>cosign verify"]
    vw["version-watch.yml<br/>bump versions.json only"]
  end
  vw -. "commit on main" .-> lint
  promote -. ":latest + SBOM" .-> cve
  promote -. ":latest" .-> audit

  classDef shared fill:#d7f0dd,stroke:#2e7d32,color:#1b3d20
  classDef local fill:#f4f4f4,stroke:#9e9e9e,color:#333
  class cve,cleanup,lint,build,arm,test,rev,promote,readme,release,notify,audit shared
  class vw local
```

| Block | Lives in | Since |
|---|---|---|
| `versions` check + build-args (in lint, build, build-arm64) | **hardened-ci** action `versions/` | v0.1.0 |
| `cve-watch` | **hardened-ci** reusable workflow | v0.3.0; Alpine package CVEs rebuilt on their own since v1.4.0 |
| `registry-cleanup` | **hardened-ci** reusable workflow, runs ITS OWN `prune-*` (checkout at `job.workflow_sha`) | v0.3.0; own scripts since v0.8.0 |
| 6 shared scripts (`build-revision`, `image-manifest`, `check-image-closure`, `prune-*`, `update-readme-tags`) | **hardened-ci** `scripts/`, reached through the `tools/` action | v0.8.0 |
| `security-audit` | **hardened-ci** reusable workflow | v1.0.0 |
| `build-push` jobs (lint ... notify) | **hardened-ci** reusable workflow + `.github/hardened-ci.json` | v1.0.0; several images per repository since v1.3.0 |
| `base-watch` | **hardened-ci** reusable workflow + script `base-digests.py` | v1.2.0 |
| `python-watch` (pinned pip packages, 14-day delay, manifest regenerated in the same commit) | **hardened-ci** reusable workflow + script `python-watch.py` + `manifest/` action | v1.10.0 |
| upstream version watch | each repository | stays local (logic is per upstream) |

All nine image repositories run `build-push`, `base-watch`, `cve-watch` and
`security-audit` from here; seven of them also keep a manual
`registry-cleanup.yml` that calls the shared workflow.

On a pull request the image is built and tested from a tarball, never pushed:
`build-arm64`, `revision`, `promote` and what follows are skipped
(`validate_on_pr: true`, set by bind9, also builds both architectures on pull
requests, each on its native runner). A `push` run re-tests the exact digest
it will tag -- a gate green on the PR is not proof for the push.

Building blocks land one at a time, each one first adopted by a single canary
repository. Every block is tested here **both ways**: it passes on a conforming
fixture and it must FAIL on a fixture with one injected defect
(`.github/workflows/test.yml`).

## Building blocks

### `versions` -- versions.json is the only place a version is written

A version written in two places drifts without anything failing (a local build
shipped 7.7.3 while CI published 8.0.0; an `.env.example` still said 8.0.2 when
`versions.json` said 8.0.7). This action makes `versions.json` authoritative:

```yaml
- name: Versions
  id: versions
  uses: jbsky/hardened-ci/versions@<sha> # vX.Y.Z
- uses: docker/build-push-action@v7
  with:
    build-args: ${{ steps.versions.outputs.build-args }}
```

1. **Check** (`scripts/versions-build-args.py --check`) fails on: a version ARG
   (`*_VERSION`, `*_VER`, `*_SHA256`, `*_COMMIT`, `*_TAG`) with a default value; an ARG with no
   key, or a key feeding no ARG; an ARG without a fail-fast guard; a
   `FROM alpine` with no digest, two Alpine tags in one Dockerfile, or a tag that
   differs from `.alpine` when that key exists; a `docker/build-push-action` step not fed by the generated
   build-args *in the same job* (the `prep` scan build included); a
   `NAME_VERSION=value` copy in `.env.example`, compose or the Makefile.
2. **Output** `build-args`: one `NAME=value` per line.

A repository that publishes several images from one `versions.json` (one
`Dockerfile` per subdirectory, no root `Dockerfile`) is checked as a whole: a
key must feed an ARG in at least one of them, and each ARG's guard is looked
up in the Dockerfile that consumes it.

Naming rule: key `foo` -> `FOO_VERSION`, `foo_sha256` -> `FOO_SHA256`,
`foo_commit` -> `FOO_COMMIT`, `foo_tag` -> `FOO_TAG`, `c-icap` -> `C_ICAP_VERSION`; `alpine` is the tag
of the `FROM alpine` lines -- optional, and best left out: the `FROM` is then the
only source, so a Dependabot bump passes on its own. More generally, a key named after the base image of a `FROM` (`php`
for `FROM php:8.5.11-fpm-alpine@sha256:...`) feeds no ARG: it is the branch
that image follows, and every `FROM php:` must be digest-pinned and tagged
inside it (`8.5` accepts `8.5.11-fpm-alpine`, rejects `8.6.0` and `8.50.1`).

Local builds use the same script: `make build` runs
`docker compose build $(scripts/versions-build-args.py --docker)`; a bare
build fails at the Dockerfile guard in under a second.

`scripts/test_versions_build_args.py` holds one test per rule: each injects a
single defect into a conforming repository and requires the matching error.

### `cve-watch` -- daily re-audit of the published image (reusable workflow)

The final images are `FROM scratch`: no apk database, a scanner sees nothing.
`build-push` attests a CycloneDX SBOM of the `prep` stage on every published
digest; `cve-watch` verifies that attestation on `:latest` (signed by this
repository's `build-push`), runs Trivy on it, and keeps one `cve` issue per
image: opened on a fixable HIGH/CRITICAL CVE, commented when the list changes,
closed when it is empty. No SBOM = one "audit impossible" issue, never a
silent "0 CVE". The issue mentions the repository owner, so the e-mail does
not depend on Watch settings.

```yaml
on:
  schedule: [{cron: '30 5 * * *'}]
  workflow_dispatch:
    inputs: {selftest: {type: boolean, default: false}}
permissions: {contents: read, issues: write, packages: read}
jobs:
  watch:
    uses: jbsky/hardened-ci/.github/workflows/cve-watch.yml@<sha> # vX.Y.Z
    permissions: {contents: write, issues: write, packages: read, actions: write}
    with:
      images: '["php-fpm-hardened"]'
      selftest: ${{ inputs.selftest == true }}
```

An **Alpine package CVE is rebuilt on its own** (`rebuild: false` opts out).
`apk upgrade` in the `prep` stage takes the fixed version at the next build,
so there is nothing to decide -- but a build with no commit on a revision
input promotes nothing: `<version>.<revision>` already exists, the `revision`
job skips the promotion and the run stays green without publishing. The
`rebuild` job therefore stamps one comment line in the Dockerfile
(`scripts/cve-stamp.py`, rewritten in place, never stacked), pushes it and
dispatches `build-push` -- the chain `base-watch` has proven. One commit and
one dispatch per repository, whatever the number of images audited.

Only `Class: os-pkgs` triggers it, and the issue says where each other fix
comes from -- `gobinary` alone is not an answer. The Go **stdlib** comes from
the compiler, so the `golang` digest fixes it and no commit does (bind9 #39).
A Go **module** depends on which binary carries it: in our `init` it is the
repository's `go.mod`; in the service binary, compiled from upstream sources,
it is upstream's dependency -- neither the `golang` digest nor a rebuild moves
it (traefik #1, `golang.org/x/net`). Trivy names each result after the binary
path, which is how the two are told apart. A non-Go application dependency is
a version bump. And **one rebuild per CVE list**: the job writes
`<!-- rebuild:<hash> -->` in the issue once `build-push` is dispatched. If the
CVE survives, the fix is not in the built Alpine index yet, and the issue
waits for a human instead of minting an identical immutable tag every morning.
The mark is written only *after* the dispatch, so a `rebuild` job that fails
(push refused, unknown image) is retried the next day rather than silently
dropped. A `build-push` that goes red *after* the dispatch is not retried --
the mark is already there -- and its own failure issue is the signal.

The `rebuild` job declares **no** `permissions` of its own: a job of a called
workflow that asks for more than the caller granted fails the whole run at
startup, with no jobs and no check run, so a repository left behind -- a
Dependabot bump moves the SHA but adds no permissions -- would go blind on
CVEs. By inheriting, the worst case is a refused push in that one job: the
audit ran, the alert went out, the failure is red and named. And
`hci-config.py --check` demands those permissions on the calling job, so the
bump PR itself goes red before anyone merges it.

`selftest: true` scans a known vulnerable image under a separate issue: the
end-to-end proof that an alert reaches the mailbox -- and never rebuilds, the
image is not ours. Tested here both ways: the issue logic *and the rebuild
decision* are replayed on the script extracted from the shipped workflow
(`tests/cve-watch/issue.test.js`), detection on two frozen SBOMs (one
vulnerable forever, one with a single fictitious package), and the stamp in
`scripts/test_cve_stamp.py` (one line, rewritten in place, invisible to
`base-digests.py`).

### `base-watch` -- the base image digests follow upstream on their own (reusable workflow)

Every `FROM` of the fleet writes tag AND digest literally: the tag documents,
the digest is what is actually built. Upstream republishes that same tag --
`golang:1.27-alpine` changed digest three times in 2026 -- and nothing in the
repository notices. Dependabot is not enough: a bump PR that was *closed* bars
it from ever proposing that dependency again, and the 2026-10-13 move produced
a PR on 1 repository out of 8.

`base-watch` resolves the current index digest of every `image:tag` referenced
by the Dockerfiles, rewrites it, commits, pushes, and dispatches `build-push`
-- the chain `version-watch` has proven (a push made with `GITHUB_TOKEN` fires
no `on: push` workflow, hence the explicit dispatch; without it the commit
would sit on main and never publish).

The **tag is never touched**: moving to `golang:1.28-alpine` or `alpine:3.25`
stays a human decision, i.e. a Dependabot PR on the `docker` ecosystem.

```yaml
on:
  schedule: [{cron: '0 7 * * *'}]        # after version-watch (6:00), no race on main
  workflow_dispatch:
    inputs: {dry_run: {type: boolean, default: false}}
permissions: {contents: read}
jobs:
  watch:
    uses: jbsky/hardened-ci/.github/workflows/base-watch.yml@<sha> # vX.Y.Z
    permissions: {contents: write, actions: write}
    with:
      dry_run: ${{ inputs.dry_run == true }}
```

**One Alpine branch per Dockerfile.** `php:8.5-fpm-alpine` moves to the next
Alpine branch without changing its name; pushed alone, it would mix two branches
in one image. `base-digests.py --alpine` reads `/etc/alpine-release` inside each
pinned base image (tags and digests do not tell) and refuses the mix: here before
the commit, and in the `Lint` job of `build-push`. `golang` is exempt, its
binaries are static. To get out of it, bump both images in the same PR.

`dry_run: true` resolves and reports, commits nothing. An unreadable digest, a
malformed one, or one that points at a single-architecture manifest is an
**error**: writing a single-arch digest would break the arm64 builds, and
skipping silently would make the watch green without having checked anything.
`scripts/base-digests.py` is stdlib-only, its resolver is injectable, and
`scripts/test_base_digests.py` covers idempotence, `--platform`, lines without
a digest (`FROM prep`, `${BASE_IMAGE}`), one image shared by three Dockerfiles,
and each of those three errors.

### `version-watch` -- versions.json follows upstream fixes (reusable workflow)

The repository declares its source under `upstream` in `.github/hardened-ci.json`
(fields: `scripts/upstream-watch.py`). Daily, the latest release of the **same
branch** (X.Y) is committed with its recomputed sha256, then built. Changing
branch stays a human decision. An archived, renamed or silent source, a
downgrade, or an end-of-life branch is a failure, never "up to date".

### `watch-notify` -- a failing watch opens one issue (reusable workflow)

Last job of a scheduled workflow: opens one issue on failure, comments only when
the cause changes, closes it when the watch is green again.

### `fleet-check` -- the rules, checked daily on every image repository

Runs here, on every `*-hardened` repository of the owner (discovered, never
listed). It sees what a repository's own CI cannot: something missing. Rules are
listed in `scripts/fleet-check.py`; any gap opens one issue here.

### `registry-cleanup` -- prune old immutable tags (reusable workflow)

Keeps the last `keep-count` (default 6) immutable tags per image plus
`:latest`, on GHCR and, when its secrets are passed, Docker Hub; the short
version tags are protected by the prune scripts themselves. Old tags would
otherwise keep pointing at genuinely vulnerable builds that stay publicly
pullable. `build-push` runs the same scripts in its `cleanup` job after every
promotion, with 6 kept; most image repositories also keep a manual
`registry-cleanup.yml` that calls this workflow.

Secrets are passed explicitly (`secrets: inherit` is not guaranteed across
repositories of a personal account), and the calling job must grant
`packages: write`.

```yaml
cleanup:
  permissions: {contents: read, packages: write}
  uses: jbsky/hardened-ci/.github/workflows/registry-cleanup.yml@<sha> # vX.Y.Z
  with:
    images: '["php-fpm-hardened"]'
  secrets:
    DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
    DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}
```

Not exercised by `test.yml` (it deletes tags): linted here, proved on a canary
by comparing tag lists before and after. Since v0.8.0 it runs this
repository's `scripts/prune-*.sh`, checked out at `job.workflow_sha` -- the
SHA of the called workflow itself (github.sha would be the caller's); only
`contents: read` is needed. actionlint does not know that context yet:
`.github/actionlint.yaml` exempts that one message for that one file.

### `tools` -- the shared scripts, at the pinned ref

The six scripts every image repository used to vendor (`build-revision.sh`,
`check-image-closure.sh`, `image-manifest.py`, `prune-ghcr-tags.sh`,
`prune-registry-tags.sh`, `update-readme-tags.sh`) live in `scripts/`, byte for
byte what the repositories carried. The action only returns their directory at
the ref the caller pinned, so a caller keeps its command lines and changes the
path:

```yaml
- id: hci
  uses: jbsky/hardened-ci/tools@<sha> # vX.Y.Z
- run: |
    REVISION=$("${{ steps.hci.outputs.dir }}/build-revision.sh" bind Dockerfile init.go go.mod versions.json)
```

Tested both ways in `test.yml` (job `scripts`): `build-revision` on a git
history with known counts for the two call forms, plus an unknown option and a
shallow clone that must both be refused; `check-image-closure` on a complete and a broken
(`libssl.so.3` missing) fixture image; `image-manifest --check` on an identical
image and on the same image plus one file. ShellCheck on every script.

`image-manifest.py --report -m image.manifest --name <image>` renders the
manifest as Markdown (named paths, ELF files, modes, owners, capabilities,
duplicates) for `$GITHUB_STEP_SUMMARY`: every build shows what it ships. It
reads the manifest, never the image -- `--check` has just proved they match.
Since v0.9.0 (from the closed `ci/inventaire-image` PRs); `--generate` output
is byte-identical to v0.8.0 (checked on a published image).

Locally, `image-manifest.py --generate` (regenerate a repository's manifest)
runs from a checkout of this repository at the ref its workflow pins:
`python3 ../hardened-ci/scripts/image-manifest.py --generate <image> -o image.manifest`.

### `build-push` -- the whole image pipeline (reusable workflow)

An image repository keeps its triggers (`on:` and `paths:`, which cannot move
into a reusable workflow) and describes what makes it different in ONE file,
read by `build-push` and `security-audit` alike (`scripts/hci-config.py`):

```json
{
  "image": "bind9-hardened",
  "version": {"key": "bind"},
  "revision": ["bind", "Dockerfile", "init.go", "go.mod", "keys/", "patches/", "versions.json"],
  "platforms": ["linux/amd64", "linux/arm64"],
  "validate_on_pr": true,
  "compose_service": null,
  "probes": [{"label": "BIND", "want": "version",
              "cmd": "docker run --rm --entrypoint named \"$IMAGE\" -v", "regex": "BIND \\K[0-9][0-9.]*"}],
  "smoke": "./scripts/test.sh \"$IMAGE\""
}
```

`version` is a `versions.json` key or `{"file": ..., "grep": ...}` (php reads
its `FROM` line); `revision` is the exact `build-revision.sh` argument list,
written once (the nginx audit once computed `.18` while CI published `.20`,
from a second copy). `hci-config.py --check` (config job) fails when a
`COPY`/`ADD` source is not a revision input (a commit touching only it would
publish nothing) or a revision input is missing from the caller's
`push.paths` (no build at all).

```yaml
jobs:
  pipeline:
    uses: jbsky/hardened-ci/.github/workflows/build-push.yml@<sha> # vX.Y.Z
    permissions: {contents: write, packages: write, id-token: write,
                  attestations: write, security-events: write, issues: write}
    secrets:
      DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}
```

The pipeline fetches this repository at `job.workflow_sha` for its actions and
scripts. See [Signing identity](#signing-identity) for how its signatures are
verified. `fixture.yml` (manual) publishes the `template/` image for real and
proves both directions: accepted for the right repository, refused for
another. `test.yml` runs the whole pipeline on `template/` in PR mode on every
PR.

#### A repository that publishes SEVERAL images

`squid-hardened` publishes three (`squid`, `c-icap`, `clamav`) and its EICAR
test exercises them **together**, through one `docker compose`, before any of
them is promoted. That is why they are one call and not three: `build` is a
matrix over the declared images, `test` runs **once** on the digests just
built, and `promote` is a matrix that only runs if that shared test passed.
Three images cannot be promoted independently when the thing being tested is
the chain.

```json
{
  "platforms": ["linux/amd64"],
  "smoke": "./scripts/test-eicar.sh",
  "images": [
    {"key": "squid", "image": "squid-hardened", "dockerfile": "squid/Dockerfile",
     "compose_service": "squid", "version": {"key": "squid"},
     "revision": ["squid", "squid/", "versions.json"], "probes": [...]},
    {"key": "c-icap", "image": "c-icap-hardened", "dockerfile": "c-icap/Dockerfile", "...": "..."}
  ]
}
```

Per image: `key` (it names CI artifacts, so `[a-z0-9-]`), `image`, `dockerfile`,
its own `version` and `revision` inputs, its `probes`, optionally
`compose_service`, `context` (defaults to the Dockerfile's directory) and
`manifest` (defaults to `<dir>/image.manifest`). Repository-wide: `platforms`,
`smoke`, `validate_on_pr`. Each image keeps **its own** revision counter -- a
commit under `squid/` must not bump `clamav`, which would republish identical
bytes under a fresh tag. `--check` enforces that each image's `COPY` sources are
covered by its own counter, resolved against its build context.

The smoke command gets `IMAGE` (the first image) and `IMAGE_<KEY>` for each one
(`IMAGE_C_ICAP`), so a cross-image test can reach all of them. A single-image
repository declares nothing new: the fields stay at the root and read as a
one-element list.

### `security-audit` -- weekly audit of the published image (reusable workflow)

Every check runs to the end (main's expected tag is published, Trivy, Grype,
cosign with the repository pin), then one `security` issue is opened or
commented, and the job fails if any check failed -- the issue AND a red run.
It is a matrix over the declared images, with one issue per image: a repository
that publishes three has three security states, and a single issue would mix
them.

### `template/` -- starting point of a new image repository

`./scripts/new-image.sh ../<app>-hardened` copies `template/` and adds the
shared scripts from `scripts/` (their reference copy; the template holds none
that could drift). The template ships with the `versions` check wired in: lint
job (`--check` + unit test), build job (`versions` action), Dockerfile without
any default and with its guard, `make build` through the generator.

CI instantiates it on every PR and proves it both ways: it passes the check,
the check fails once a version is hard-coded, a build without build-args fails
at the guard, and the built image carries the version from `versions.json`.

## The README of an image repository

Every image README follows the same outline, in English: title and badges
(build, Docker Hub, hardening tier), a short introduction, then **What is
built**, **Hardening**, **Tags**, **Usage**, the sections specific to the
image, **Build and test**, **Verification** and **License**. The Tags,
Verification and License sections use the same wording everywhere, so a
difference between two READMEs is a real difference between two images.

After each promotion, the `update-readme` job renders every version-bearing
part of the README from the values it just published
(`scripts/update-readme-tags.sh`, pushed by `scripts/publish-readme.sh`):

- the table between the `<!-- BEGIN:tags ... -->` and `<!-- END:tags -->`
  markers, one row per image;
- inline spans hidden by HTML comments: `<!--v:<image>-->...<!--/v-->` (upstream
  version) and `<!--t:<image>-->...<!--/t-->` (immutable tag);
- every tagged reference `jbsky/<image>:<tag>`, with or without a registry
  prefix; `:latest` is left alone.

These are the only places a version may appear: a guard fails the job on any
other token of the image's version family. A line that legitimately names an
old version ends with `<!-- version-fixe -->`. The tag block is derived data,
never edited by hand: a push refused because another run wrote first is
re-rendered on the new head rather than rebased, and a late run never moves a
tag backwards.

## Pinning policy

Callers pin a **full commit SHA**, with the release tag as a comment, never a
branch:

```yaml
uses: jbsky/hardened-ci/.github/workflows/cve-watch.yml@<40-char sha> # vX.Y.Z
```

- `@main` would let one push here break every image pipeline at once.
- Dependabot (`github-actions` ecosystem) in each caller proposes the bump,
  SHA and comment together. A change here is therefore one PR in this
  repository, then one bump PR per caller.
- Roll-out order: one canary repository, read its `push` run step by step
  (not only the pull-request run), then the others.

## Secrets and permissions

Reusable workflows declare the secrets they need; callers pass them
**explicitly** (`secrets: { DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }} }`),
never `secrets: inherit`. Permissions are set on the calling job; a called
workflow can only lower them.

## Signing identity

Keyless cosign signatures carry the identity of the workflow that runs the
job. Images are signed by this repository's `build-push.yml`, so the
certificate identity is `jbsky/hardened-ci/.github/workflows/build-push.yml@...`,
and the certificate also carries the calling repository. Signatures made
before the move carry the image repository's own workflow. Verifiers (image
READMEs, `cve-watch`, `security-audit`) accept both identities and always pin
the calling repository:

```sh
cosign verify ghcr.io/jbsky/<image>:<tag> \
  --certificate-identity-regexp '^https://github.com/(jbsky/<repo>|jbsky/hardened-ci)/' \
  --certificate-github-workflow-repository jbsky/<repo> \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Without the repository pin, any repository calling this public workflow would
produce an accepted identity.

## License

The contents of this repository are licensed under **Apache-2.0**, like the
image repositories, see [`LICENSE`](LICENSE). Copyright 2026 jbsky.
