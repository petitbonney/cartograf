"""Drop the repos the migration has no use for, after the analysis.

Kept:

- every repo that uses Spark, may use it (`unknown`: a branch could not be read yet),
  or has Spark-related libraries (`spark_signal`, which needs a human look);
- every repo whose poms a kept repo needs: the repos that publish an artifact a kept
  pom references as its parent, an imported BOM, a dependency or a plugin, transitively.
  These keep the analysis of the kept repos the same when it is redone from the file
  (`--analyze-only`): their framework links, parents, BOMs and Spark versions.

Never kept, even when a kept repo needs them: repos of kind `unknown` (nothing could be
read yet) and `gone` repos (no longer visible; only files written before the crawl
dropped them still have some).

Everything else (non-Maven repos, Maven repos without Spark that nothing kept needs)
is removed from `repos`. The next crawl does not find them in the file, so it reads
them again: they cost API calls on every run, not space in the file.
"""

from __future__ import annotations

from collections import defaultdict

from .resolver import ga


def _checkouts(repo: dict) -> list[dict]:
    return list((repo.get("branches") or {}).values()) + list((repo.get("tags") or {}).values())


def _poms(repo: dict) -> list[dict]:
    return [f for c in _checkouts(repo) for f in c.get("poms") or [] if "error" not in f]


def _referenced(facts: dict) -> set[str]:
    """Artifacts whose poms the analysis of `facts` may read."""
    out: set[str] = set()
    par = facts.get("parent")
    if par:
        out.add(ga(par.get("groupId"), par.get("artifactId")))
    for d in facts.get("dependencyManagement", []):
        if d.get("scope") == "import":
            out.add(ga(d.get("groupId"), d.get("artifactId")))
    for d in facts.get("dependencies", []) + facts.get("plugins", []) + facts.get("pluginManagement", []):
        out.add(ga(d.get("groupId"), d.get("artifactId")))
    return out


def _excluded(repo: dict) -> bool:
    return repo.get("status") == "gone" or repo.get("kind") in ("gone", "unknown")


def _wanted(repo: dict) -> bool:
    if _excluded(repo):
        return False
    spark = repo.get("spark") or {}
    return spark.get("uses", "unknown") != "no" or bool(spark.get("signals"))


def prune(state: dict) -> dict[str, int]:
    """Remove the repos nothing needs from `state["repos"]`, in place.

    Returns how many were removed, as {"non_maven": n, "no_spark": n, "unknown": n,
    "gone": n}. The caller re-runs the analysis, so the `frameworks` section, the review
    list and the counts only describe what is kept.
    """
    repos: dict = state.get("repos") or {}
    publishers: dict[str, set[str]] = defaultdict(set)
    for path, r in repos.items():
        if _excluded(r):
            continue
        for f in _poms(r):
            publishers[ga(f.get("groupId"), f.get("artifactId"))].add(path)

    keep = {path for path, r in repos.items() if _wanted(r)}
    todo = sorted(keep)
    while todo:
        path = todo.pop()
        for f in _poms(repos[path]):
            for a in _referenced(f):
                for dep in sorted(publishers.get(a, ())):
                    if dep not in keep:
                        keep.add(dep)
                        todo.append(dep)

    dropped = {"non_maven": 0, "no_spark": 0, "unknown": 0, "gone": 0}
    for path in sorted(set(repos) - keep):
        r = repos.pop(path)
        if r.get("status") == "gone" or r.get("kind") == "gone":
            dropped["gone"] += 1
        elif r.get("kind") == "unknown":
            dropped["unknown"] += 1
        elif any(b.get("maven") for b in (r.get("branches") or {}).values()):
            dropped["no_spark"] += 1
        else:
            dropped["non_maven"] += 1
    return dropped
