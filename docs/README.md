# cartograf design docs

How cartograf works and why it is built this way. For installing and running it, see the [project README](../README.md). For the web UI, see [web/README.md](../web/README.md).

| Document | Contents |
|---|---|
| [decisions.md](decisions.md) | Goal, scope, and the design decisions with their reasons |
| [crawl.md](crawl.md) | Inventory, branch selection, incremental skip, fetching poms, API failures |
| [analysis.md](analysis.md) | Pom parsing, the Maven resolver, link detection, versions, classification, Spark |
| [review.md](review.md) | The `review` list: every item type and what to do with it |
| [output-format.md](output-format.md) | The JSON file: schema, determinism, use as state |
| [architecture.md](architecture.md) | Code map, dependencies, tests, security notes |
| [limits-and-future.md](limits-and-future.md) | Known limits, risks, out-of-scope work, open questions |

## In one paragraph

cartograf draws the scope of a Spark on-prem to cloud migration. It finds which Maven repos use Spark, directly or through a framework, and at which effective version. Every Spark repo is out of the migration until someone puts it in from the web UI, and the decision is kept across runs. Repos the migration has no use for (non-Maven, or Maven without Spark and needed by no Spark repo) are not kept in the file.

Some GitLab repositories are "frameworks": their name ends with a common suffix (e.g. `-framework`). cartograf lists every project in the given groups, reads each one's `pom.xml` files through the GitLab API (default branch plus the most recently committed branch), and finds which repos use which framework, and at which version, by matching the Maven coordinates the framework repos publish. It writes one JSON file that is both the report and the state for the next, incremental run. Nothing is cloned, built, or executed.

## Flow

```
groups ──► inventory ──► branch selection ──► incremental skip ──► fetch + parse poms
           (crawl.md)                                               (crawl.md, analysis.md)
                                                                           │
                                     stored pom facts (in the output file) ◄┘
                                                    │
                                                    ▼
                    analysis: resolver → links → versions → classification → Spark → review
                    (analysis.md, review.md)       pure function, no network
                                                    │
                                                    ▼
                                cartography.json (output-format.md) ──► web UI
```

The crawl only gathers facts. The analysis is recomputed from the stored facts on every run, so `--analyze-only` can redo it without the network, for example after changing the suffix. After the analysis, the crawl reads the framework releases that repos use but no branch has (at their tags), and the analysis runs again.

The file holds three kinds of data: **facts** from the crawl, **derived** fields recomputed by the analysis, and **decisions** made in the web UI (`migration`), which neither the crawl nor the analysis changes.
