# Crawl

The crawl ([crawl.py](../cartograf/crawl.py)) talks to GitLab and produces pom facts. It does not decide anything about frameworks except which repos get their tags read, and which framework releases are read at their tags (from the analysis's `versions_not_in_crawl`).

## 1. Authentication check

`GET /user` first. A 401 means the token is rejected; a 403 means it lacks `read_api`. Both stop the run with exit code 1. The user name goes into `meta.token_user`.

## 2. Inventory

For each group (numeric ID or full path, URL-encoded):

```
GET /groups/:id/projects?include_subgroups=true&archived=false&with_shared=false&order_by=id&sort=asc
```

- Paginated (100 per page), following `Link: rel=next` or `x-next-page`.
- Projects are deduplicated by ID, since groups can overlap.
- A group that returns 404 or 403 is a warning and is listed in `meta.last_run.missing_groups`. If **no** group is accessible, the run fails.
- Groups come from `--groups`, `--groups-file` (one per line, `#` comments), or, when neither is given, `meta.groups` from the existing output file.

Then, in parallel (`--workers`, default 8):

- `GET /projects/:id/repository/branches` (paginated) for every project: head SHA and commit date of each branch.
- For framework repos only, and unless `--no-tags`: `GET /projects/:id/repository/tags` (the 100 most recently updated). The highest release-looking tag (`v1.2.3`, `1.2.3`, `name-1.2.3`, `release/1.2.3`) becomes `latest_tag`.

A repo with no branches is recorded with `empty_repo: true`.

## 3. Branch selection

Per repo ([`select_branches`](../cartograf/crawl.py)):

1. The default branch, always.
2. The `--extra-branches` other branches with the most recent commits (default 3, stored in `meta`), leaving out a branch when:
   - it matches an excluded pattern: `dependabot/*`, `renovate/*`, `renovate-*`, plus any `--exclude-branch` globs,
   - GitLab reports it as merged into the default branch (`merged`), so it holds nothing the default branch lacks, or
   - its head is a commit already picked (a copy of another selected branch).

There is no age limit: in teams that branch off and never merge back, the default branch can be abandoned and the live code can sit on a branch untouched for months. Undated branches come last; ties on commit date are broken by branch name. All of this comes from the branch listing, so it costs no extra request; each selected branch then costs one tree request plus its poms (step 5), once per head commit.

Each selected branch is analyzed and stored on its own; a repo uses Spark if any of them does. Branch versions are compared between the default branch and the most recent other branch only: when they differ, a `branch_disagreement` (framework) or `spark_branch_disagreement` review item is raised.

## 4. Incremental skip

For each selected (project, branch), the stored branch (matched through the project ID) is reused without any further call when all of these hold:

- `--full` was not given,
- `meta.facts_version` equals the code's `FACTS_VERSION` (bumped when the stored pom facts change shape, which forces a full re-fetch once),
- the stored SHA equals the current head SHA,
- the stored branch has no `fetch_error` and was actually read (`maven` is set).

Otherwise it is fetched. `--dry-run` stops here and prints `fetch` / `reuse` per branch without writing anything.

Each new repo entry also keeps, from the old one (matched by project ID): `migration` (always, a decision made in the web UI) and, for frameworks, `tags` (the release tag poms, unless `--full`).

Repos in the old file that are no longer in the inventory (deleted, archived, moved out of the groups, or no longer visible) are dropped, with their facts and any migration decision, and counted in `meta.last_run.gone`. Their poms leave the resolver index too: a kept repo whose parent or BOM only such a repo published gets an `unresolved_parent` or an unresolved version.

Repos dropped by an earlier run (non-Maven, or Maven without Spark and needed by no Spark repo) are not in the old file, so they have nothing to reuse: their branches are fetched again on every run.

## 5. Fetch

Per branch to fetch, in parallel:

1. `GET /projects/:id/repository/tree?recursive=true&ref=<sha>&pagination=keyset` and keep every blob named `pom.xml` (at the root or in any folder).
2. Drop paths matching the excluded pom globs: `src/test`, `src/it`, `target`, `node_modules` (at any depth), plus any `--exclude-pom-path` globs. These are test fixtures and build output, not modules.
3. No pom left: the branch is `maven: false`, so it is not inspected again until it gets a new commit.
4. Otherwise download each pom with `GET /projects/:id/repository/files/:path/raw?ref=<sha>` and parse it (see [analysis.md](analysis.md#pom-parsing)). A pom that fails to parse, or vanished, is stored as `{path, error}`.

Files are read at the **SHA**, not the branch name, so a push during the run cannot mix two commits.

## 6. Release tags in use

After the fetch, the CLI runs the analysis, which lists for each framework the versions repos use but no crawled branch or tag has (`frameworks.<fw>.versions_not_in_crawl`). For each one ([`fetch_tag_poms`](../cartograf/crawl.py)):

1. `GET /projects/:id/repository/tags?search=<version>`, keeping tags whose name reads as that version (`v1.2.3`, `1.2.3`, `name-1.2.3`, …). `v1.2.3` is preferred, then `1.2.3`, then by name.
2. The poms at the tag's commit are read like a branch's and stored under `repos.<fw>.tags.<name>` with `sha` and `version`.

The analysis then runs again, since an old release can point at older ones (its parent, other frameworks); up to three rounds. Each version is tried once per run. A version with no tag, or whose tag was already read, is logged and stays in `versions_not_in_crawl`. Stored tags are never re-read, since release tags don't move; `--full` drops them. `--no-tags` and `--dry-run` skip this step.

## Progress

Each network step shows a progress bar on stderr: `groups` (project listing), `branches+tags` (or `branches` with `--no-tags`), `poms` (changed branches only; the note counts unchanged branches and errors) and `release poms` (once per round of step 6). On a terminal the bar redraws in place and warnings print above it; when stderr is not a terminal (CI, a pipe), each step logs one INFO line when it ends, and every 10 s while it runs. Per-group project counts and each release tag read are logged at DEBUG (`--verbose`).

## 7. HTTP behaviour

[gitlab_client.py](../cartograf/gitlab_client.py):

- One `requests.Session` per worker thread, pool sized to `--workers`.
- Retries 429, 500, 502, 503, 504 and network errors, up to 6 times. Delay honours `Retry-After`, else exponential backoff (1, 2, 4… s, capped at 60 s) with jitter.
- 401 → `AuthError` (stops the run). 404 → `NotFound`. Anything else → `GitLabError`.
- The number of requests is reported in `meta.last_run.api_requests`.

## 8. API failures

A failure never makes the tool forget what it knew:

| Failure | What is stored | Review item |
|---|---|---|
| Branch listing fails for a repo | The previous run's branches and facts are kept; repo gets `inventory_error`. | `inventory_error` |
| A branch's new commit can't be read | The previous facts of that branch are kept, `facts_sha` names the commit they come from, and `sha` is the new head. | `fetch_error` (with `facts_sha`) |
| Same, with no earlier facts | Branch has no `maven` field, so its kind is `unknown`. A repo with no other readable Maven branch is `unknown` and dropped after the analysis; the next run reads it again. | `fetch_error` |
| Tag listing fails | Previous `latest_tag` is kept. | none (logged) |
| A release tag can't be read | Nothing stored; tried again next run. | `framework_version_not_in_crawl` |

Failed branches are always retried on the next run, since a `fetch_error` disables the incremental skip. An `AuthError` mid-run aborts and leaves the output file untouched; so does Ctrl-C.
