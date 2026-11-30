# Limits, risks, and future work

## Known limits (by design)

- **No transitive resolution.** Only what a pom and its crawled ancestors declare is seen.
- **No Gradle**, and Maven `<profiles>` are not read.
- **Exact versions only across repos.** A parent or BOM from another repo is used only when that exact version is on a crawled branch (in practice, a framework's current default or recent branch). Older framework releases are reported as `parent_version_not_in_crawl`, not guessed.
- **Approximate version ordering** for `1.2.3[-qualifier]`. Anything else leaves `behind` unset.
- **Two branches per repo** at most. Release branches older than the most recent one are not read.
- **Visibility is the token user's.** Repos they can't see don't exist for the tool (`meta.token_user`).
- **Latest tag** is taken from the 100 most recently updated tags of a framework.

## Risks to watch

- **Rate limits.** Retries honour `Retry-After` with backoff; lower `--workers` on a busy instance.
- **Large repos.** The recursive tree listing is paginated and can be long; only `pom.xml` blobs are kept, and test/build folders are skipped.
- **Parents only in Nexus** (corporate or Spring parents). Reported as `unresolved_parent`; never a failure.
- **Renamed or moved repos.** State is keyed by project ID, so they are followed. A new repo reusing an old path while the old one is `gone` gets a `(gone #id)` key.
- **Suffix too broad or too narrow.** Shows up as `framework_without_pom` or `weak_signal`.

## Out of scope for now

- Graph rendering (Mermaid/Graphviz), CSV export. These can be generated from the output file; the web UI covers browsing.
- Transitive dependencies, Gradle.
- Scheduled or CI execution of the crawl. (CI only builds and publishes the web UI.)

## Open questions

- Is there an intermediate corporate parent pom? The `unresolved_parent` items of a real run answer this; if it lives in GitLab, its group should be added.
- Are the defaults right for this instance: a 90-day window for the recent branch, and the bot-branch patterns `dependabot/*`, `renovate/*`, `renovate-*`? Both are configurable per run and stored in `meta`.
- If the output file becomes too large to diff comfortably, move pom facts to a sidecar cache.

## Possible next steps

- Read older framework release tags' poms so `parent_version_not_in_crawl` parents and BOMs can resolve.
- Optional Nexus lookup for external parents and BOMs (read-only).
- More branches per repo (e.g. `release/*`) behind an option.
