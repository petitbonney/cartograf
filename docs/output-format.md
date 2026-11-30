# Output file

One file, default `cartography.yaml` (`cartography.json` with `--format json`). It is the report, the input of the web UI, and the state of the next run. The format is chosen from `--format`, else from the file extension.

## Shape

```yaml
meta:
  generated_at: "2026-11-25T15:30:00+01:00"
  gitlab_url: "https://gitlab.example.com"
  token_user: jdoe                 # results reflect this user's visibility
  suffix: "-framework"
  groups: [grp-a, grp-b]
  branch_window_days: 90
  exclude_branches: ["dependabot/*", "renovate/*", "renovate-*"]
  exclude_pom_paths: ["src/test/*", "*/src/test/*", ...]
  facts_version: 1                 # shape of stored pom facts; a change forces a full re-fetch
  counts: {repos_seen, maven, non_maven, unknown, frameworks, linked, adhoc, gone}
  review_counts: {<type>: n, ...}
  last_run: {projects, branches, fetched, reused, fetch_errors, gone, missing_groups, api_requests}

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

repos:
  grp/svc-a:                       # keyed by path, matched across runs by project_id
    project_id: 456
    name: svc-a
    web_url: "https://gitlab.example.com/grp/svc-a"
    default_branch: main
    status: active                 # active | gone (+ gone_since)
    kind: linked                   # framework | linked | adhoc | non-maven | unknown | gone
    uses: {grp/acme-framework: {main: ["3.4.0"], feature/x: ["3.5.0"]}}
    latest_tag: "..."              # frameworks only
    empty_repo: true               # only when there are no branches
    inventory_error: "..."         # only when listing branches failed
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

review:
  - {type: unresolved_parent, parent: "org.springframework.boot:spring-boot-starter-parent", ...}
```

Field meanings are in [analysis.md](analysis.md) and [review.md](review.md).

## Facts vs derived fields

Per branch, `sha`, `committed_at`, `default`, `maven`, `poms`, `fetch_error`, `facts_sha` are **facts** from the crawl. Everything else (`kind`, `framework_links`, `uses`, `frameworks`, `review`, `meta.counts`, `meta.review_counts`) is **derived** and recomputed on every run. Storing the parsed pom facts (not raw XML) keeps the file self-sufficient: the analysis can be redone for unchanged repos when the rules or the framework set change, with no network.

`--suffix`, `--groups`, `--url`, and `--branch-window-days` default to the values stored in `meta`, so a later run needs no arguments.

## Determinism

The same input gives the same bytes, so the file diffs cleanly in git:

- keys sorted (`sort_keys=True`), lists sorted where order carries no meaning (poms by path, links, review items, `used_by`, `uses` versions)
- no YAML anchors/aliases, line width 4096 (no wrapping)
- written to a temporary file then renamed, so an interrupted run never leaves a half-written file

## YAML quoting

Unquoted `3.10` and `1.0` load as floats, and `no`/`on`/`yes`/`off` as booleans in YAML 1.1. To keep every version a string, [store.py](../cartograf/store.py) writes **double-quoted** any string that is not a plain identifier (`[A-Za-z_][A-Za-z0-9_./@+-]*`) or that is one of `y n yes no on off true false null nan inf ~` in any case. Loading uses `yaml.safe_load`; dumping uses a `SafeDumper` subclass; no custom tags. [tests/test_store.py](../tests/test_store.py) checks the round trip.

## Size

Only needed pom fields are stored and empty keys are dropped. If the file grows too large, the pom facts could move to a sidecar cache file; this has not been needed so far.

## Sharing

The file names internal repositories, the GitLab URL, and the token's user. Publish it only on an access-controlled site. See the publishing notes in [web/README.md](../web/README.md#publish).
