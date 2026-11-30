# Analysis

The analysis ([analyze.py](../cartograf/analyze.py), [resolver.py](../cartograf/resolver.py)) is a pure function over the stored facts: no network. It recomputes every derived field on each run (`kind`, `framework_links`, `uses`, `frameworks`, `review`, `meta.counts`, `meta.review_counts`), which is what makes `--analyze-only` possible.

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

Every successfully parsed pom of every repo and branch, `gone` repos included, becomes a `PomRef` (project ID, repo path, branch, is-default, facts). The resolver indexes them by `groupId:artifactId` and by checkout (project, branch).

## Framework artifacts

Frameworks are repos whose slug or name ends with the suffix. Their artifacts are the `groupId:artifactId` of every pom on their analyzed branches (root and modules). If two frameworks publish the same artifact, the first in path order owns it and an `artifact_collision` review item is raised.

For each framework, `frameworks.<path>` records:

- `branches.<name>.version`: the effective version of the root pom (`pom.xml`, else the shallowest pom)
- `version_default_branch`
- `latest_tag`: highest release tag (see [crawl.md](crawl.md#2-inventory))
- `latest`: `latest_tag` if there is one, else `version_default_branch`. This is what links are compared to.
- `used_by`, `links_to` (frameworks it uses itself), `artifacts`

## Parent chain

For a pom with a `<parent>`, the resolver looks for the parent's `groupId:artifactId` among crawled poms:

1. **Same checkout** (multi-module reactor): coordinates are trusted. Among several matches, the one at `relativePath` (default `../pom.xml`) wins.
2. **Other repos**: only an **exact version** match counts. The parent's version expression is resolved with the child's own properties. Among matches, a default-branch pom is preferred.
3. Not found:
   - no pom with those coordinates → `unresolved_parent` (e.g. a corporate or Spring parent that lives only in Nexus)
   - coordinates exist, but not at that version (typically an older framework release) → `parent_version_not_in_crawl`, with the versions that are available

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

For each pom on a non-gone branch, a link is recorded wherever a framework artifact appears:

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

Per repo (`kind`), in this order: `gone` if no longer visible; `framework` if the name matches; `linked` if any branch has a link; `adhoc` if any branch is Maven; `unknown` if any branch is unknown (or branches could not be listed and none are stored); else `non-maven`.

A framework can also use other frameworks; that shows in its `framework_links`, its `uses`, and `frameworks.<path>.links_to`.

`uses` summarizes a repo: framework → branch → sorted list of resolved versions (`"unresolved"` when null).
