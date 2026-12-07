# Limits, risks, and future work

## Known limits (by design)

- **No transitive resolution.** Only what a pom and its crawled ancestors declare is seen.
- **No Gradle or sbt**, and Maven `<profiles>` are not read. A Spark job built with sbt, or with Spark only in a profile, is not seen as using Spark.
- **Spark through artifacts outside the crawl is not seen.** Only crawled repos (frameworks, libraries, parents) are followed. A Spark dependency that comes through a library published elsewhere is missed.
- **Spark signals are name-based.** `com.sparkjava:spark-core` (a web framework) shows up as a Spark-related signal; it is never counted as Spark.
- **Exact versions only across repos.** A parent or BOM from another repo is used only when that exact version is on a crawled branch or a framework release tag that was read. Framework releases repos use are read at their tags; a version with no matching tag is reported (`framework_version_not_in_crawl`), not guessed. Non-framework repos' releases are not read.
- **Approximate version ordering** for `1.2.3[-qualifier]`. Anything else leaves `behind` unset.
- **A few branches per repo**: the default branch and the `--extra-branches` (default 3) most recently committed others. A repo with Spark only on an older branch is missed unless N is raised.
- **Visibility is the token user's.** Repos they can't see don't exist for the tool (`meta.token_user`).
- **Latest tag** is taken from the 100 most recently updated tags of a framework.

## Risks to watch

- **Rate limits.** Retries honour `Retry-After` with backoff; lower `--workers` on a busy instance.
- **Large repos.** The recursive tree listing is paginated and can be long; only `pom.xml` blobs are kept, and test/build folders are skipped.
- **Parents only in Nexus** (corporate or Spring parents). Reported as `unresolved_parent`; never a failure.
- **Renamed or moved repos.** State is keyed by project ID, so they are followed. Repos no longer visible are dropped, so their poms no longer resolve parents or BOMs for the kept repos.
- **Suffix too broad or too narrow.** Shows up as `framework_without_pom` or `weak_signal`.

## Out of scope for now

- Graph rendering (Mermaid/Graphviz), CSV export. These can be generated from the output file; the web UI covers browsing.
- Transitive dependencies, Gradle.
- Scheduled or CI execution of the crawl. (CI only builds and publishes the web UI.)

## Open questions

- Is there an intermediate corporate parent pom? The `unresolved_parent` items of a real run answer this; if it lives in GitLab, its group should be added.
- Are the defaults right for this instance: 3 extra branches per repo, and the bot-branch patterns `dependabot/*`, `renovate/*`, `renovate-*`? Both are configurable per run and stored in `meta`.
- If the output file becomes too large to diff comfortably, move pom facts to a sidecar cache.

## Possible next steps

- Optional Nexus lookup for external parents and BOMs (read-only).
