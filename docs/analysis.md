# Analysis

The analysis ([analyze.py](../cartograf/analyze.py), [resolver.py](../cartograf/resolver.py)) is a pure function over the stored facts: no network. It recomputes every derived field on each run (`kind`, `framework_links`, `uses`, `spark`, `frameworks`, `review`, `meta.counts`, `meta.review_counts`), which is what makes `--analyze-only` possible.

## Pom parsing

[pom_parser.py](../cartograf/pom_parser.py) uses `defusedxml` (no entity expansion, no external entities) and ignores namespaces, so poms with or without the Maven namespace parse the same. Only what the analysis needs is kept; empty keys are dropped to keep the file small:

- `groupId`, `version` (inherited from `<parent>` when absent), `artifactId` (required), `packaging` (default `jar`)
- `parent`: `groupId`, `artifactId`, `version`, `relativePath` (an explicit empty `<relativePath/>` is kept as `""`)
- `properties`
- `dependencyManagement` and `dependencies`: `groupId`, `artifactId`, `version`, `scope`, `type`
- `plugins` and `pluginManagement` (under `<build>`): `groupId` (default `org.apache.maven.plugins`), `artifactId`, `version`
- `modules`
- `urls`: `<url>`, `<scm><url|connection|developerConnection>` (only used for weak signals)
- `path` within the repo

Errors (empty file, invalid XML, root not `<project>`, no `<artifactId>`) are stored as `{path, error}` and reported as `pom_error`.

## Pom index

Every successfully parsed pom of every repo and branch becomes a `PomRef` (project ID, repo path, branch, is-default, facts). Framework poms read at release tags (`repos.<fw>.tags`) join the index as checkouts named `tag:<name>`: parents, BOMs and artifacts of older releases then resolve, but tags are not analyzed as usages themselves. The resolver indexes them by `groupId:artifactId` and by checkout (project, branch).

## Framework artifacts

Frameworks are repos whose slug or name ends with the suffix. Their artifacts are the `groupId:artifactId` of every pom on their analyzed branches and read release tags (root and modules). If two frameworks publish the same artifact, the first in path order owns it and an `artifact_collision` review item is raised.

For each framework, `frameworks.<path>` records:

- `branches.<name>.version`: the effective version of the root pom (`pom.xml`, else the shallowest pom)
- `version_default_branch`
- `latest_tag`: highest release tag (see [crawl.md](crawl.md#2-inventory))
- `latest`: `latest_tag` if there is one, else `version_default_branch`. This is what links are compared to.
- `used_by`, `links_to` (frameworks it uses itself), `artifacts`
- `spark_versions`: framework version → Spark versions it brings, for every branch and release tag read
- `versions_not_in_crawl`: versions repos use (through a link, a parent, or a dependency followed for Spark) that no branch or read tag has. The crawl reads these at their release tags ([crawl.md](crawl.md#6-release-tags-in-use)); what is left is reported as `framework_version_not_in_crawl`.

## Parent chain

For a pom with a `<parent>`, the resolver looks for the parent's `groupId:artifactId` among crawled poms:

1. **Same checkout** (multi-module reactor): coordinates are trusted. Among several matches, the one at `relativePath` (default `../pom.xml`) wins.
2. **Other repos**: only an **exact version** match counts. The parent's version expression is resolved with the child's own properties. Among matches, a default-branch pom is preferred.
3. Not found:
   - no pom with those coordinates → `unresolved_parent` (e.g. a corporate or Spring parent that lives only in Nexus)
   - coordinates exist, but not at that version on any branch or read release tag (typically an old release of a non-framework parent, or a framework release without a readable tag) → `parent_version_not_in_crawl`, with the versions that are available

The chain stops at the first unresolved parent, and that stop is quoted in the `reason` of anything that needed a value from higher up. Cycles and chains deeper than 20 are cut.

## Properties

`${...}` is interpolated in the context of the pom being analyzed:

1. Properties merged along the resolved parent chain, nearest pom wins.
2. Built-ins: `project.version`, `project.groupId`, `project.artifactId`, `project.packaging`, `project.parent.version|groupId|artifactId`, the `pom.*` aliases, and the deprecated bare `version`, `groupId`, `artifactId`, `parent.version`, `parent.groupId`.

Interpolation is recursive with cycle detection. Any undefined property makes the whole value unresolved, with the missing names in `reason`. Inherited `${project.version}` follows Maven semantics: it is the child's version, not the parent's.

## Managed versions

A dependency with no `<version>`:

1. Explicit `dependencyManagement` entries anywhere up the parent chain win (nearest first), interpolated in the child's context.
2. Otherwise BOM imports (`scope=import`) up the chain. A BOM is only used if it is crawled **at the exact version** imported. It is searched recursively (its own chain and its own imports), with its entries interpolated in the BOM's context.
3. Not found → unresolved, with the reason listing BOMs that were not available in the crawl and where the parent chain stopped.

`managed_by` names where the version came from, e.g. `com.acme:acme-bom:3.4.0 (bom) <- com.acme:acme-parent:3.4.0`.

A plugin with no `<version>` takes it from `pluginManagement` up the chain, or from `plugins` declared in an ancestor.

## Link detection

For each pom on a branch, a link is recorded wherever a framework artifact appears:

| `type` | Where |
|---|---|
| `parent` | the pom's `<parent>` |
| `bom` | `dependencyManagement` entry with `scope=import` |
| `dependency` | `<dependencies>` |
| `plugin` | `plugins` or `pluginManagement` |
| `inherited` | declared in an ancestor pom **from another repo** (e.g. a corporate parent that itself uses a framework). `inherited_type` keeps the original type, `via` names the ancestor. |

Inherited links are only computed when the pom's immediate parent is in another repo; modules inheriting from their own repo's root are already covered by the root's links. A framework's links to its own artifacts are ignored, and so are inherited links back to the ancestor's own repo.

Links are deduplicated and sorted.

## Version per link

Each link has:

- `declared`: the raw expression (`${acme.version}`, `3.4.0`, or `null` when managed)
- `resolved`: the interpolated value, or `null`
- `status`:

| `status` | Meaning |
|---|---|
| `resolved` | explicit version, resolved |
| `managed` | no version, taken from dependencyManagement/pluginManagement or a BOM (`managed_by` says which) |
| `unresolved` | `resolved: null`, with a `reason` |
| `range` | `[1.0,2.0)`, `LATEST`, `RELEASE`, or anything with a comma |
| `snapshot` | ends with `-SNAPSHOT` |

- `framework_latest`: the framework's `latest`
- `behind`: `true`/`false` when `resolved` and `framework_latest` can be ordered; absent otherwise

Version ordering approximates Maven for `1.2.3[-qualifier]`: numeric parts compared with zero padding; `final`, `ga`, `release` count as releases; a qualified version sorts before its release; two different pre-release qualifiers are not comparable. Anything else is not comparable.

## Classification

Per branch (`branches.<name>.kind`):

| kind | When |
|---|---|
| `unknown` | never read (fetch failed, no earlier facts) |
| `non-maven` | no pom |
| `framework` | repo is a framework |
| `linked` | at least one framework link |
| `adhoc` | Maven, no framework link |

Per repo (`kind`), in this order: `framework` if the name matches; `linked` if any branch has a link; `adhoc` if any branch is Maven; `unknown` if any branch is unknown (or branches could not be listed and none are stored); else `non-maven`. `unknown` and `non-maven` repos are not kept (see [What is kept](#what-is-kept)).

A framework can also use other frameworks; that shows in its `framework_links`, its `uses`, and `frameworks.<path>.links_to`.

`uses` summarizes a repo: framework → branch → sorted list of resolved versions (`"unresolved"` when null).

## Spark

[spark.py](../cartograf/spark.py). A **Spark artifact** is `org.apache.spark:spark-*` (`spark-core_2.12`, `spark-sql_2.13`, …). Only `<dependencies>` count as usage. A `dependencyManagement` entry alone only sets a version.

### Usage per pom

For each pom, the Spark artifacts that reach it, each with `via`:

| `via` | Where the Spark dependency is |
|---|---|
| `direct` | the pom's own `<dependencies>`, a parent in the same repo, or a module of the same checkout it depends on |
| `parent` | the `<dependencies>` of a parent pom from another repo that is not a framework (Maven inherits them) |
| `framework` | a framework: its parent pom declares Spark, or the pom depends on a framework artifact that brings Spark, followed through other frameworks |
| `library` | a dependency on a crawled artifact from a repo that is not a framework |

Dependencies are followed to the crawled pom at the **exact version** used (a framework release tag counts). A dependency on a module of the same checkout is followed on coordinates alone. If the version is not in the crawl, Spark is reported only when another crawled version of that artifact brings it. The version is then `null` with a reason, and a framework version goes into `versions_not_in_crawl`.

Maven scopes are recorded (`scope`) but never used to drop anything. A framework that declares Spark `provided` still makes its users Spark repos.

### Effective version

Per pom and Spark artifact, as Maven would pick it, as far as static data allows:

1. The pom's own `dependencyManagement`, up its parent chain and BOMs, overrides any transitive version (`status: managed`, `managed_by`).
2. A Spark dependency declared in the pom or inherited from a parent is resolved in the pom's context: an explicit version or property (`resolved`), else its management (`managed`).
3. Otherwise the version the framework or library brings, resolved in that pom's own context (`transitive`, with `through`).
4. The nearest declaration wins: a declared dependency beats a transitive one.

Each usage has `pom`, `artifact`, `via`, `declared`, `resolved`, `status`, and when relevant `scope`, `through`, `framework`, `managed_by`, `reason`.

### Branch and repo summaries

`branches.<name>.spark`:

- `uses`: `yes`, `no` (no Spark, or not Maven), `unknown` (never read)
- `versions`: distinct resolved versions; `version`: the one version when there is exactly one
- `version_status`: `conflict` (several versions), `unresolved` (none), `range`, `snapshot`, else how the version was found: `resolved` > `managed` > `transitive`
- `via`, `scala` (from the `_2.12` suffix), `scopes`, `frameworks`, `usages`
- `signals`: Spark-related artifacts that are not Spark (`io.delta:*`, any group or artifact containing `spark`), with version and pom. They never make a repo use Spark.

`repos.<path>.spark` summarizes the branches: `uses` is `yes` if any branch uses Spark, else `unknown` if any branch was never read, else `no`. `version` and `version_status` come from the default branch when it uses Spark, else from the most recently committed other branch that does (`branch` names it). `versions` holds the versions per branch. `via`, `scala`, `frameworks` and `signals` (as `groupId:artifactId`) cover all branches.

`meta.counts.spark` and `meta.counts.spark_unknown` count kept repos. A kept repo is Spark `unknown` when a branch was never read and no read branch uses Spark.

### Migration scope

`repos.<path>.migration` is a decision, not a fact or a derived field: the web UI writes it, the crawl copies it forward, the analysis ignores it. A repo is in the migration only when `migration.in_scope` is `true`. Without `migration` it is undecided, which counts as out; `in_scope: false` means it was left out on purpose, unless `skipped` is `true`: skipped on the Scope page, still undecided. Only repos whose Spark use is `yes` or `unknown` can be put in or left out.

Leaving a framework out also leaves out every undecided repo under it: the repos that use it, directly or through another framework. Those get `migration.framework`, the nearest framework out of the migration above them. Repos with a decision of their own keep it, and a framework that is in stops the cascade. Putting a framework in makes the repos it took out undecided again, and the ones under them in turn. Giving such a repo a reason makes it its own decision: it drops `framework` and stays out.

### What is kept

After the analysis, [prune.py](../cartograf/prune.py) removes from `repos` what the migration has no use for, and the analysis runs again on what is left, so `frameworks`, `review` and `meta.counts` describe the kept repos only. Kept: repos whose Spark use is `yes` or `unknown` or that have Spark `signals`, and, transitively, every repo that publishes an artifact a kept pom references as its parent, an imported BOM, a dependency or a plugin. Never kept: repos of kind `unknown` (nothing read yet: the next crawl reads them again) and `gone` repos (only older files hold them). Everything else is dropped and counted in `meta.last_run.dropped` (`non_maven`, `no_spark`, `unknown`, `gone`).
