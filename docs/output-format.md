# Output file

One JSON file, default `cartography.json`. It is the report, the input of the web UI, and the state of the next run.

## Shape

Outline, with comments (the file itself is JSON):

```text
meta:
  generated_at: "2026-11-25T15:30:00+01:00"
  gitlab_url: "https://gitlab.example.com"
  token_user: jdoe                 # results reflect this user's visibility
  suffix: "-framework"
  groups: [grp-a, grp-b]
  extra_branches: 3               # other branches read besides the default one
  exclude_branches: ["dependabot/*", "renovate/*", "renovate-*"]
  exclude_pom_paths: ["src/test/*", "*/src/test/*", ...]
  facts_version: 1                 # shape of stored pom facts; a change forces a full re-fetch
  counts: {repos_seen, maven, non_maven, frameworks, linked, adhoc, spark, spark_unknown}
  review_counts: {<type>: n, ...}
  last_run: {projects, branches, fetched, reused, fetch_errors, gone, tags_fetched, missing_groups, api_requests,
             dropped: {no_spark, non_maven, unknown, gone}}   # gone: repos of the old file no longer visible

frameworks:
  grp/acme-framework:
    project_id: 123
    status: active
    branches: {main: {sha: "...", version: "3.5.0"}}
    artifacts: ["com.acme:acme-parent", "com.acme:acme-bom", ...]
    version_default_branch: "3.5.0"
    latest_tag: "3.5.0"
    latest: "3.5.0"
    used_by: [grp/svc-a, ...]
    links_to: [...]                # only if it uses other frameworks
    spark_versions: {"3.4.0": ["3.3.2"], "3.5.0": ["3.5.1"]}   # framework version -> Spark versions
    versions_not_in_crawl: ["3.1.0"]   # used by repos, not on any branch or read tag

repos:
  grp/svc-a:                       # keyed by path, matched across runs by project_id
    project_id: 456
    name: svc-a
    web_url: "https://gitlab.example.com/grp/svc-a"
    default_branch: main
    status: active
    kind: linked                   # framework | linked | adhoc (non-maven, unknown and gone repos are not kept)
    uses: {grp/acme-framework: {main: ["3.4.0"], feature/x: ["3.5.0"]}}
    latest_tag: "..."              # frameworks only
    empty_repo: true               # only when there are no branches
    inventory_error: "..."         # only when listing branches failed
    spark:
      uses: yes                    # yes | no | unknown
      branch: main                 # where version comes from
      version: "3.3.2"             # null when unresolved or conflicting
      version_status: transitive   # resolved | managed | transitive | unresolved | conflict | range | snapshot
      via: [framework]             # direct | parent | framework | library
      versions: {main: ["3.3.2"], feature/x: ["3.5.1"]}
      scala: ["2.12"]
      frameworks: [grp/acme-framework]
      signals: ["io.delta:delta-core_2.12"]
    migration:                     # a decision made in the web UI; none means undecided (out)
      in_scope: false              # true: in the migration; false: left out on purpose
      reason: "decommissioned"
      framework: grp/acme-framework  # only when left out with this framework (undecided again if it is put in)
      skipped: true                # only when skipped on the Scope page: still undecided (in_scope false), for a later pass
      updated_at: "2026-11-30T10:14:57+01:00"
    tags:                          # frameworks only: release tags read because repos use them
      v3.4.0: {sha: "...", version: "3.4.0", maven: true, poms: [...]}
    branches:
      main:
        sha: "..."
        committed_at: "..."
        default: true
        maven: true
        kind: linked
        fetch_error: "..."         # only after a failed fetch
        facts_sha: "..."           # only then: the commit the poms below come from
        poms: [<parsed facts, see analysis.md>, ...]
        framework_links:
          - framework: grp/acme-framework
            artifact: "com.acme:acme-parent"
            type: parent           # parent | bom | dependency | plugin | inherited
            pom: pom.xml
            declared: "${acme.version}"
            resolved: "3.4.0"
            status: resolved       # resolved | managed | unresolved | range | snapshot
            framework_latest: "3.5.0"
            behind: true
            managed_by: "..."      # status managed only
            reason: "..."          # resolved null only
            via: "..."             # type inherited only
            inherited_type: bom    # type inherited only
        spark:                     # as the repo's, per branch, plus scopes and usages
          usages:
            - pom: pom.xml
              artifact: "org.apache.spark:spark-sql_2.12"
              via: framework
              declared: "${spark.version}"
              resolved: "3.3.2"
              status: transitive
              scope: provided
              through: "com.acme:acme-spark:3.4.0 (grp/acme-framework)"
              framework: grp/acme-framework
          signals: ["io.delta:delta-core_2.12:2.4.0 (pom.xml)"]

review:
  - {type: unresolved_parent, parent: "org.springframework.boot:spring-boot-starter-parent", ...}
```

Field meanings are in [analysis.md](analysis.md) and [review.md](review.md).

## Facts, derived fields, decisions

Per branch, `sha`, `committed_at`, `default`, `maven`, `poms`, `fetch_error`, `facts_sha` are **facts** from the crawl, and so are a framework's `tags`. Everything else (`kind`, `framework_links`, `uses`, `spark`, `frameworks`, `review`, `meta.counts`, `meta.review_counts`) is **derived** and recomputed on every run. `migration` is a **decision** made in the web UI: the crawl copies it forward by project ID and the analysis never changes it. Storing the parsed pom facts (not raw XML) keeps the file self-sufficient: the analysis can be redone for unchanged repos when the rules or the framework set change, with no network.

`--suffix`, `--groups`, `--url`, and `--extra-branches` default to the values stored in `meta`, so a later run needs no arguments.

## Determinism

The same input gives the same bytes, so the file diffs cleanly in git:

- keys sorted (`sort_keys=True`), lists sorted where order carries no meaning (poms by path, links, review items, `used_by`, `uses` versions)
- two-space indentation, UTF-8 kept as is (`ensure_ascii=False`), a final newline
- written to a temporary file then renamed, so an interrupted run never leaves a half-written file

## Versions stay strings

Versions are always JSON strings (`"3.10"`, `"1.0"`), so nothing turns them into numbers. The web UI reads the file with `JSON.parse` and writes its download with the same key order and indentation as [store.py](../cartograf/store.py), so a downloaded file diffs cleanly against one the CLI wrote.

## Size

Only needed pom fields are stored and empty keys are dropped. If the file grows too large, the pom facts could move to a sidecar cache file; this has not been needed so far.

## Sharing

The file names internal repositories, the GitLab URL, and the token's user. Publish it only on an access-controlled site. See the publishing notes in [web/README.md](../web/README.md#publish).
