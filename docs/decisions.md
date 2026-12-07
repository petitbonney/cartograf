# Goal and decisions

## Goal

Draw the scope of a Spark on-prem to cloud migration: which repositories use Spark, at which effective version, and which of them are in the migration.

This sits on a cartography of Maven dependencies across GitLab repositories, focused on **framework** repositories, because many repos use Spark through a framework.

- Some central repos (frameworks) share a common suffix in their repository name.
- Which repos use which framework is not known up front.
- Input: the suffix and a list of GitLab groups on one GitLab instance.
- Output: for every repo, whether it is a framework, a repo linked to one or more frameworks (with the framework version it uses), an ad hoc Maven repo (no framework), or not a Maven repo.

## Decisions

| Topic | Decision | Why |
|---|---|---|
| Where it runs | A local script run by a person who can read all target repos, not a GitLab CI job. | Visibility follows the person's access; no CI token with wide read rights is needed. |
| How it runs | [run-in-docker.sh](../run-in-docker.sh) runs it in a throwaway `python:3.13-slim` container. A corporate CA and a PyPI mirror can be passed in. | Nothing to install on the host except Docker. |
| Language | Python 3.10+ (container uses 3.13). | Simple HTTP + XML + JSON work, good stdlib. |
| Auth | Personal access token in `GITLAB_TOKEN`, scope `read_api`. URL from `--url`, `GITLAB_URL`, or the stored `meta.gitlab_url`. | `read_api` covers the tree, raw file, branch and tag endpoints; no clone, so no `read_repository`. |
| Token handling | Sent only in the `PRIVATE-TOKEN` header. Never logged, never in a URL, never written to the output. The token's user name is recorded in `meta.token_user`. | Output files get shared; results depend on whose token was used. |
| Framework identification | A repo is a framework if its **path slug or display name** ends with the suffix. The suffix is not looked for in artifactIds. | The suffix is a repo naming convention, not a Maven one. |
| Link detection | Match on Maven coordinates (`groupId:artifactId`) published by framework repos, not on text search for the suffix. | Text search gives false positives; coordinates are what Maven uses. Text hits that don't match are still reported as `weak_signal`. |
| Analysis scope | Static parsing of `pom.xml`. No `mvn`, no transitive resolution, no profiles. | Fast, safe (no code from the repos runs), no Nexus access needed. |
| Never guess | A version that cannot be resolved from crawled data is `null` with a `reason`, and goes to `review`. | A wrong version is worse than an honest unknown. |
| Branches | Default branch plus the 3 most recently committed other branches (`--extra-branches`), whatever their age, skipping bot branches, branches merged into the default one and duplicate heads. | There is no branch convention, and work often never goes back to the default branch: a single recent branch inside a 90-day window missed repos whose live code sat on an older or second branch. Recency comes free with the branch listing; "commits ahead of the default branch" would cost a request per branch and favours old, long-diverged branches when the default branch is abandoned. |
| Re-runs | Incremental: only (project, branch) pairs whose head SHA changed are re-fetched. `--full` re-fetches everything. | Hundreds of repos; most don't change between runs. |
| Output | One JSON file, which is also the incremental state. Deterministic so it diffs in git. YAML was dropped. | One artifact to keep, share, and diff. JSON has no type guessing (`3.10` stays a string without quoting rules), and the web UI can write it back without a YAML library. |
| State key | Repos are matched across runs by **project ID**; displayed by path. | Renames and moves change the path, not the ID. |
| Failures | A failed API call never erases what is known: earlier facts are kept and flagged, and the call is retried next run. With no earlier facts the repo is `unknown`, never `non-maven`, and is left out of the file until a run reads it. | One flaky call should not make a repo lose its framework links. |
| Viewing | A static web UI ([web/](../web/)) reads the output file in the browser. | Easier to browse than JSON; no server, the file is not uploaded. |
| Scale | Hundreds of repos, an unknown share of them Maven. | |
| What is kept | After the analysis, only repos that use Spark (or may: Spark `unknown`, Spark signals) and the repos whose poms those need (parent, imported BOM, dependency, plugin, transitively) stay in the file. Non-Maven repos, Maven repos without Spark, repos nothing could be read from yet and repos no longer visible are dropped, and the analysis runs again on what is left. | The file is about the migration; the rest is noise. Keeping the poms the Spark repos need keeps `--analyze-only` giving the same result. The cost: dropped repos are not in the file, so the next crawl reads them again (one tree call per branch for non-Maven repos, plus the poms for Maven ones). |
| What "uses Spark" means | An `org.apache.spark:spark-*` artifact reaches the repo through its poms, a crawled parent, or a framework or library it depends on. Maven scopes are not used to drop anything. | A repo built on a Spark framework that declares Spark `provided` still runs Spark and has to migrate. |
| Spark-related libraries | Delta, connectors and other `*spark*` artifacts are signals, not usage. | They usually come with Spark; alone, they need a human look (`spark_signal`). |
| Effective Spark version | Maven mediation as far as static data allows: the repo's own management overrides what a framework brings, and a declared dependency wins over a transitive one. Several versions on a branch are a `conflict`. | The version that will run is the one that matters for the migration. |
| Older framework releases | When repos use a framework version no branch has, the poms at its release tag are read, a few rounds deep. | Without them, a framework's Spark version, parents and BOMs for that release stay unknown. Bounded: only versions in use. |
| Migration scope | Every Spark repo (and every repo not read yet) is out of the migration until it is put in. A repo with no `migration` is undecided; `in_scope: true` puts it in, `in_scope: false` (optional reason) records that it was looked at and left out. The web UI's Scope page goes through the undecided ones, frameworks first. | Nothing enters the migration without someone deciding it; undecided and left out are kept apart so the Scope page only shows what is left to look at. |
| Where scope decisions live | In the same JSON file, per repo. The crawl copies them forward by project ID; the analysis never touches them. The web UI downloads the updated file. | One file to keep. When decisions end up in two copies (a crawl run on a copy without them, or two people deciding apart), the web UI merges the decisions of one into the other: the open file's repos and facts stay, the stronger decision wins (in or out > skipped > none), the more recent one on a conflict, and the framework cascade runs again on the result. |
| Output format | JSON only. | See above; YAML is no longer read or written. |

## Scope

In scope: frameworks and their users within the given groups, as visible to the token's user, on up to four branches per repo (with the default `--extra-branches`).

Out of scope: see [limits-and-future.md](limits-and-future.md).
