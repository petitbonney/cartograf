# cartograf

Inventories the GitLab repositories in a Spark on-prem to cloud migration: which Maven repos use Spark, at which effective version, and which of them are in the migration.

- A repo **uses Spark** when an `org.apache.spark:spark-*` artifact reaches it: declared in its own poms, inherited from a parent, or brought by a framework (or another crawled library) it depends on. Its **effective Spark version** follows Maven's rules as far as static data allows. Spark-related libraries (Delta, connectors) are reported as signals only.
- Every Spark repo is **out of the migration** until someone puts it in. The web UI's **Scope** page goes through the undecided repos one card at a time (frameworks first, swipe or arrow keys); leaving a framework out also leaves out the undecided repos under it. Repos skipped there stay undecided and are saved as skipped, so whoever gets the file next can go over the skipped ones only. The web UI downloads the updated file, named with the date and time, and the next crawl keeps the decisions.
- Only what the migration needs is kept: repos that use Spark (or may: not read yet, or Spark-related libraries), and the repos whose poms they need (parents, BOMs, frameworks, libraries). Non-Maven repos and Maven repos without Spark are left out of the file and read again on each run.

Under this sits a map of Maven framework usage:

- A **framework** is a repository whose name ends with a given suffix (e.g. `-framework`).
- Every other repo in the given groups is classified as **linked** (uses at least one framework, with the version it uses), **adhoc** (Maven, no framework) or **non-maven**. Repos the migration does not need are then dropped (see above), and so are repos nothing could be read from yet (the GitLab API failed) and repos no longer visible to the token.
- Links are found by Maven coordinates (`groupId:artifactId`) published by the framework repos: `parent`, `bom` (import), `dependency`, `plugin`, and `inherited` (through an intermediate parent pom from another repo, e.g. a corporate parent).
- When repos use an older framework release than its branches, that release's poms are read at its tag, so its parent, BOM and Spark version resolve.
- Static `pom.xml` parsing only, read through the GitLab API. Nothing is cloned or executed, and Maven is not run.
- The output is a single JSON file that also serves as incremental state. On later runs only branches whose head SHA changed are re-fetched.

See [docs/](docs/README.md) for the design: how the crawl, the analysis and the output file work, and why.

## 1. Create a token

GitLab → avatar → **Edit profile → Access tokens → Add new token**, scope **`read_api`**, with a short expiry. The results only show what this token's user can see; the user name is recorded in `meta.token_user`.

## 2. Run (Docker in WSL)

[run-in-docker.sh](run-in-docker.sh) runs the tool in a throwaway `python:3.13-slim` container. Nothing is installed in WSL apart from Docker. The commands below are bash.

Clone the project into the WSL filesystem (e.g. `~/cartograf`), not under `/mnt/c/...`. [.gitattributes](.gitattributes) keeps LF line endings, so the script runs as is.

**Certificate.** Give the path to your CA certificate (PEM, as found in `/usr/local/share/ca-certificates`). The container trusts it on top of the usual public CAs, for both pip and GitLab. Leave `CA_CERT` unset if you don't need one.

```bash
export CA_CERT=/usr/local/share/ca-certificates/corp.crt
```

**PyPI mirror.** If public PyPI is blocked, point pip at your internal index. The script passes both variables into the container when they are set:

```bash
export PIP_INDEX_URL=https://nexus.example.com/repository/pypi/simple
```

```bash
export PIP_TRUSTED_HOST=nexus.example.com
```

**Token and URL.** `read -s` keeps the token out of shell history and off the screen:

```bash
read -rsp 'GitLab token: ' GITLAB_TOKEN; echo; export GITLAB_TOKEN
```

```bash
export GITLAB_URL=https://gitlab.example.com
```

Put the `export` lines (except the token) in `~/.bashrc` to set them once.

First a dry run, which lists what would be fetched and writes nothing:

```bash
./run-in-docker.sh --suffix=-framework --groups grp-a,grp-b --dry-run
```

Then the real run:

```bash
./run-in-docker.sh --suffix=-framework --groups grp-a,grp-b
```

With the wrapper, only the project folder is mounted, so `--output` must point inside it. Later runs can omit `--suffix`, `--groups`, and `--url`. They are read back from `meta` in the existing output file:

```bash
./run-in-docker.sh
```

An older `cartography.yaml` is not read: the output is JSON only. Run once more with `--suffix` and `--groups` to start a `cartography.json`.

### Options

| Option | Meaning |
|---|---|
| `--suffix` | repo-name suffix that marks a framework (matched on the repo path slug or display name) |
| `--groups a,b` / `--groups-file f` | group IDs or full paths (subgroups included, archived projects excluded) |
| `--url` | GitLab base URL (else `$GITLAB_URL`) |
| `--output` | JSON output and state file, default `cartography.json` |
| `--extra-branches N` | besides the default branch, read the N most recently committed other branches, whatever their age (default 3; bot branches, branches merged into the default one and duplicate heads are skipped) |
| `--exclude-branch GLOB` | extra branches to ignore (defaults: `dependabot/*`, `renovate/*`, `renovate-*`) |
| `--exclude-pom-path GLOB` | extra pom paths to ignore (defaults skip `src/test`, `src/it`, `target`, `node_modules`) |
| `--workers N` | concurrent API requests (default 8). Retries 429/5xx with backoff and honors `Retry-After` |
| `--full` | ignore stored SHAs and re-fetch everything |
| `--analyze-only` | no network: re-run the analysis on stored facts, e.g. after changing the suffix |
| `--dry-run` | inventory + branch selection only |
| `--no-tags` | skip reading framework tags: the "latest" version, and the poms of older releases repos use |

Exit codes: `0` ok, `1` GitLab/auth error (including 401 or no accessible group), `2` usage error. Groups that return 404/403 are listed as warnings and in `meta.last_run.missing_groups`.

## 3. Read the output

Outline (the file is JSON):

```text
meta:        # run parameters, counts, review_counts, last_run stats
frameworks:  # per framework: artifacts, version per branch, latest_tag, latest, used_by, links_to
repos:       # per repo (keyed by path, matched across runs by project_id)
  grp/svc:
    kind: linked
    uses: {grp/acme-framework: {main: ["3.4.0"]}}
    spark:                      # uses (yes|no|unknown), version, version_status, via, versions per branch,
                                # scala, frameworks, signals
    migration:                  # only once decided in the web UI: {in_scope: true|false, reason, framework, skipped, updated_at}
    tags:                       # frameworks only: poms read at release tags that repos use
    branches:
      main:
        sha, committed_at, default, maven
        poms: [...]             # parsed pom facts (what the analysis runs on)
        fetch_error, facts_sha  # only after a failed fetch: poms are those of commit facts_sha
        framework_links:
          - framework, artifact, type, pom, declared, resolved, status,
            framework_latest, behind, managed_by | via + inherited_type | reason
        spark:                  # the branch summary plus one usage per pom and Spark artifact
review:      # items that need a human look
```

- `status`: `resolved` (explicit version), `managed` (no version, taken from dependencyManagement/pluginManagement of the parent chain or an imported BOM), `unresolved` (`resolved: null` plus a `reason`), `range`, `snapshot`.
- `framework_latest`: the framework's latest release tag if it has one, else its default-branch pom version. `behind` is only set when the two versions are comparable.
- Branches: the default branch, plus the 3 most recently committed other branches (`--extra-branches`), whatever their age. Each is analyzed separately; a repo uses Spark if any of them does.
- `spark.version_status`: `resolved` (declared in the repo), `managed` (the repo's dependencyManagement, parents or BOMs), `transitive` (brought by a framework or library), `unresolved`, `conflict` (several Spark versions on one branch), `range`, `snapshot`. `spark.via`: `direct`, `parent`, `framework`, `library`.
- API failures don't erase what is known. If a branch's new commit can't be read, its previous facts are kept and `facts_sha` names the commit they come from. If the branches can't be listed, the previous run's branches are kept and the repo gets `inventory_error`. With no earlier facts, the branch is `unknown`, and a repo with nothing read is dropped from the file. Both are retried on the next run.

### Review types

| type | meaning |
|---|---|
| `spark_version_unresolved` / `spark_version_conflict` | a Spark branch whose version can't be read, or that has several |
| `spark_branch_disagreement` | default branch and most recent other branch use different Spark versions (often an upgrade in progress) |
| `spark_signal` | a Spark-related library (Delta, a connector) without Spark |
| `framework_version_not_in_crawl` | repos use framework versions that no branch or release tag provided |
| `unresolved_parent` | parent not in the crawl (e.g. corporate or Spring parent in Nexus), grouped by parent with the poms using it. **Check this first after the first run**: a recurring corporate parent shows up here. |
| `parent_version_not_in_crawl` | parent coordinates are crawled, but not at that version: no branch has it, and for a framework no release tag with it could be read. Managed versions inherited from it stay unresolved. |
| `unresolved_version` / `range_version` / `snapshot_version` | per framework link |
| `branch_disagreement` | default branch and most recent other branch use different framework versions |
| `weak_signal` | the suffix appears in coordinates or `<url>`/`<scm>` that do not match a known framework (a framework outside the crawl, or naming drift) |
| `pom_error` | unparsable or empty pom |
| `fetch_error`, `inventory_error` | API failure reading a branch, or listing a repo's branches. Earlier facts are kept (`facts_sha` names their commit), and both are retried on the next run |
| `artifact_collision`, `framework_without_pom` | the same artifact is published by two frameworks, or a framework repo has no pom |

## 4. View the results in a browser

[web/](web/) is a static web UI for the output file. It shows:

- the Spark migration scope: a **Scope** page to decide repo by repo (swipe or arrow keys), a checkbox per repo, a **Download JSON** button for the updated file, and a **Scope list (JSON)** button on the Overview for the list of repos in the migration, each marked framework, linked (with the frameworks it uses) or ad hoc
- Spark versions and how Spark comes in
- frameworks and the versions in use
- per-repo details with links to GitLab
- the review queue It is plain files after the build, so it can be hosted on GitHub Pages or GitLab Pages. See [web/README.md](web/README.md).

The page opens a `cartography.json` you choose or drop on it. The file is read in the browser and not uploaded. It can also open a file published with the site, named in `config.json`. Only publish it that way on an access-controlled site: it names internal repositories, the GitLab URL and the token's user.

## 5. Limitations (by design)

- No transitive resolution beyond crawled repos, no Gradle or sbt, and profiles (`<profiles>`) are not read. Spark declared only in a profile, or brought by an artifact that is not in the crawl, is not seen.
- A parent or BOM from another repo is only used when the exact version is in the crawl (a framework's current branches). Older versions are reported, not guessed.
- Inherited `${project.version}` follows Maven semantics: it is interpolated in the child's context.
- Version comparison approximates Maven ordering for `1.2.3[-qualifier]`. Anything else gives `behind` unset.

## 6. Development

```bash
./run-in-docker.sh --test -q
```

Web UI: see [web/README.md](web/README.md).

Code map: [gitlab_client.py](cartograf/gitlab_client.py) (HTTP, pagination, retry) · [pom_parser.py](cartograf/pom_parser.py) · [resolver.py](cartograf/resolver.py) (parent chain, properties, management, versions) · [analyze.py](cartograf/analyze.py) (links, classification, review) · [spark.py](cartograf/spark.py) (Spark usage and version) · [prune.py](cartograf/prune.py) (which repos are kept) · [crawl.py](cartograf/crawl.py) (inventory, branch selection, incremental fetch) · [store.py](cartograf/store.py) (deterministic JSON, atomic write) · [cli.py](cartograf/cli.py).
