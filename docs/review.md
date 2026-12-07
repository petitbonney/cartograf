# Review list

`review` holds what the tool would not decide on its own. Items are sorted by type, then content; `meta.review_counts` counts them per type. The web UI groups them, most useful first.

## Item types

| type | Raised when | Key fields | What to do |
|---|---|---|---|
| `spark_version_unresolved` | A branch uses Spark, but some Spark artifacts have no readable version. One item per branch. | `repo`, `branch`, `artifacts`, `detail` | `detail` gives the reasons: undefined property, framework version not in the crawl, parent chain stop. |
| `spark_version_conflict` | Several Spark versions on one branch, e.g. the repo pins one and a framework brings another. | `repo`, `branch`, `versions`, `detail` | Usually a real mismatch to settle before migrating. |
| `spark_branch_disagreement` | The default branch and the most recent other branch use different Spark versions. | `repo`, `versions` | Often a Spark upgrade in progress. |
| `spark_signal` | A branch has Spark-related libraries (Delta, connectors) but no Spark. | `repo`, `branch`, `detail` | Spark may come from outside the crawl or a profile; decide whether the repo belongs in the migration. |
| `framework_version_not_in_crawl` | Repos use framework versions that no branch or release tag provided. | `framework`, `versions` | Tag missing or named unusually. Spark versions and managed versions through those releases stay unresolved. |
| `unresolved_parent` | A parent's `groupId:artifactId` is not in the crawl. One item per parent, listing every pom using it. | `parent`, `versions`, `poms`, `count` | **Check first after a first run.** A recurring parent here is likely a corporate parent in Nexus. If it is in GitLab, add its group; managed versions and inherited links through it will then resolve. |
| `parent_version_not_in_crawl` | The parent is crawled, but not at the requested version: no branch has it, and for a framework no release tag with it could be read. One item per parent version. | `parent`, `available`, `poms`, `count` | Usually a repo on an old framework release. Versions it would inherit stay unresolved; the `parent` link itself still records the version. |
| `parent_cycle` | A parent chain loops or exceeds 20 levels. | `poms` | Inspect the poms. |
| `unresolved_version` | A framework link has no resolvable version. | `repo`, `branch`, `pom`, `artifact`, `declared`, `link_type`, `detail` | `detail` says why: undefined properties, missing management entry, BOM not in the crawl, or where the parent chain stops. |
| `range_version` | The version is a range, `LATEST` or `RELEASE`. | as above + `resolved` | Not comparable; pin it if possible. |
| `snapshot_version` | The version is a `-SNAPSHOT`. | as above + `resolved` | Often fine on a feature branch; suspicious on the default branch. |
| `branch_disagreement` | The default branch and the most recent other branch use different versions of the same framework. | `repo`, `framework`, `versions` | Often an upgrade in progress. |
| `weak_signal` | The suffix appears in a pom's own, parent, dependency or plugin coordinates, or in `<url>`/`<scm>`, without matching a known framework artifact. Not raised for framework repos. | `repo`, `branch`, `pom`, `detail` | A framework outside the groups, or naming drift between repo and artifacts. |
| `artifact_collision` | Two framework repos publish the same `groupId:artifactId`. | `artifact`, `frameworks`, `detail` | Forks or copies; the first in path order owns the artifact. |
| `framework_without_pom` | A repo name ends with the suffix but has no pom on any analyzed branch. | `repo` | Not a Maven framework, or the suffix is too broad. |
| `pom_error` | A pom is empty, invalid XML, not a `<project>`, or has no `<artifactId>`. | `repo`, `branch`, `pom`, `detail` | Excluded from analysis. Add an `--exclude-pom-path` if it is a fixture. |
| `fetch_error` | Reading a branch failed. | `repo`, `branch`, `detail`, `facts_sha` (if older facts are used) | Retried automatically on the next run. |
| `inventory_error` | Listing a repo's branches failed. | `repo`, `detail` | Retried automatically on the next run. |

## First-run checklist

1. `spark_signal` and `spark_version_unresolved`: is Spark coming from somewhere the crawl does not see?
2. `framework_version_not_in_crawl`: do the framework's release tags follow a readable name?
3. `unresolved_parent`: is there a shared corporate parent? If it is in GitLab, widen `--groups`.
4. `weak_signal`: are there frameworks outside the groups, or artifacts named differently from their repo?
5. `framework_without_pom` and `artifact_collision`: is the suffix right?
6. `pom_error`: test fixtures to exclude?
7. Re-run with `--analyze-only` after changing only the suffix; re-run normally after changing groups.
