"""Spark usage and the effective Spark version, from the stored pom facts (no network).

A pom uses Spark when an `org.apache.spark:spark-*` artifact reaches it through:

- `direct`: its own `<dependencies>`, or those of a parent in the same repo
- `parent`: the `<dependencies>` of a parent pom from another repo (Maven inherits them)
- `framework`: a framework, either as a parent that declares Spark or as a dependency
  on a framework artifact that brings Spark (followed through other frameworks too)
- `library`: a dependency on a crawled artifact from a repo that is not a framework

Maven scopes are not used to drop anything: a repo built on a Spark framework uses
Spark even when the framework declares it `provided`.

Versions follow Maven's mediation as far as static data allows: the repo's own
dependencyManagement (parent chain and BOMs) overrides what a framework brings, a
declared dependency wins over a transitive one, and a version that cannot be read
from crawled data stays `null` with a reason. Nothing is guessed.
"""

from __future__ import annotations

import json
import re

from .resolver import PomRef, Resolver, ga, is_range, is_snapshot, version_status

SPARK_GROUP = "org.apache.spark"
_SCALA_RE = re.compile(r"_(\d+(?:\.\d+)?)$")


def is_spark(group: str | None, artifact: str | None) -> bool:
    return group == SPARK_GROUP and (artifact or "").startswith("spark-")


def is_signal(group: str | None, artifact: str | None) -> bool:
    """Spark-related, but not Spark itself: Delta, connectors, `*-spark*` libraries."""
    if is_spark(group, artifact):
        return False
    g, a = (group or "").lower(), (artifact or "").lower()
    return g == "io.delta" or g.startswith("io.delta.") or "spark" in g or "spark" in a


def scala_version(artifact: str) -> str | None:
    """`spark-sql_2.12` -> `2.12`."""
    m = _SCALA_RE.search(artifact)
    return m.group(1) if m else None


class SparkAnalyzer:
    """Spark usages per pom, memoized. `missing` collects framework versions that were needed
    but are not in the crawl, as {framework path: {version, ...}}."""

    def __init__(self, res: Resolver, owner: dict[str, str], fw_paths: set[str]):
        self.res = res
        self.owner = owner
        self.fw_paths = fw_paths
        self._memo: dict[tuple, list[dict]] = {}
        self._stack: set[tuple] = set()
        self.missing: dict[str, set[str]] = {}

    # -- per pom ------------------------------------------------------------

    def effective(self, ref: PomRef) -> list[dict]:
        """The Spark artifacts in effect for `ref`: nearest wins, per artifact."""
        best: dict[str, list[dict]] = {}
        for u in self.usages(ref):
            cur = best.get(u["artifact"])
            if cur is None or u["_depth"] < cur[0]["_depth"]:
                best[u["artifact"]] = [u]
            elif u["_depth"] == cur[0]["_depth"]:
                cur.append(u)
        out = []
        for artifact in sorted(best):
            for u in best[artifact]:
                v = {k: val for k, val in u.items() if not k.startswith("_")}
                v["pom"] = ref.path
                out.append(v)
        return _dedup(out)

    def usages(self, ref: PomRef) -> list[dict]:
        if ref.key in self._memo:
            return self._memo[ref.key]
        if ref.key in self._stack:
            return []
        self._stack.add(ref.key)
        try:
            out = self._collect(ref)
        finally:
            self._stack.discard(ref.key)
        self._memo[ref.key] = out
        return out

    def _collect(self, ref: PomRef) -> list[dict]:
        res = self.res
        chain, _ = res.chain(ref)
        out: list[dict] = []
        for anc in chain:
            via = self._via(ref, anc)
            for d in anc.facts.get("dependencies", []):
                g, a = d.get("groupId"), d.get("artifactId")
                if is_spark(g, a):
                    u = {"artifact": ga(g, a), "via": via, "_depth": 0, **self._version(ref, d, g, a)}
                    if d.get("scope"):
                        u["scope"] = d["scope"]
                    if via != "direct":
                        u["through"] = f"{res.coords(anc)} ({anc.repo})"
                        if via == "framework":
                            u["framework"] = anc.repo
                    out.append(u)
                else:
                    out.extend(self._follow(ref, d, g, a))
        return out

    def _via(self, ref: PomRef, anc: PomRef) -> str:
        if anc.repo == ref.repo:
            return "direct"
        return "framework" if anc.repo in self.fw_paths else "parent"

    def _version(self, ref: PomRef, d: dict, g: str, a: str) -> dict:
        """Version of a dependency declared in `ref` or one of its ancestors, in `ref`'s context."""
        if d.get("version"):
            v, miss = self.res.resolve(d["version"], ref)
            out = {"declared": d["version"], "resolved": v, "status": version_status(v, False)}
            if v is None:
                out["reason"] = f"undefined properties: {', '.join(miss)}" if miss else "no version"
            return out
        m = self.res.managed_dependency(ref, g, a)
        if not m["found"]:
            return {"declared": None, "resolved": None, "status": "unresolved", "reason": m["reason"]}
        out = {"declared": m["declared"], "resolved": m["resolved"],
               "status": version_status(m["resolved"], True), "managed_by": m["managed_by"]}
        if m["resolved"] is None:
            out["reason"] = f"undefined properties: {', '.join(m['missing'])}"
        return out

    def _follow(self, ref: PomRef, d: dict, g: str | None, a: str | None) -> list[dict]:
        """Spark brought in by a dependency on another crawled artifact."""
        coord = ga(g, a)
        candidates = self.res.by_ga.get(coord)
        if not candidates:
            return []
        res = self.res
        # A module of the same checkout: the reactor builds it, coordinates are enough.
        same = [c for c in candidates if c.checkout == ref.checkout]
        if same:
            target = same[0]
            sub = self.usages(target)
            return [{**u, "_depth": u["_depth"] + 1, **self._override(ref, u)} for u in sub]

        ver = self._version(ref, d, g, a)
        fw = self.owner.get(coord)
        via = "framework" if fw else "library"
        target = res.find(coord, ver["resolved"]) if ver["resolved"] else None
        if target is None:
            # Not crawled at this version. Only report Spark if a crawled version of the
            # artifact does bring it, and never guess which Spark version this one has.
            if not any(self.usages(c) for c in candidates):
                return []
            if fw and ver["resolved"] and not is_range(ver["resolved"]) and not is_snapshot(ver["resolved"]):
                self.missing.setdefault(fw, set()).add(ver["resolved"])
            known = sorted({v for c in candidates if (v := res.effective_version(c))})
            why = (f"{coord}:{ver['resolved']} is not in the crawl" if ver["resolved"]
                   else f"the version of {coord} is unresolved")
            artifacts = sorted({u["artifact"] for c in candidates for u in self.usages(c)})
            out = []
            for art in artifacts:
                u = {"artifact": art, "via": via, "declared": None, "resolved": None, "status": "unresolved",
                     "through": f"{coord}:{ver['resolved'] or '?'}",
                     "reason": f"{why}; crawled versions ({', '.join(known)}) bring Spark",
                     "_depth": 1}
                if fw:
                    u["framework"] = fw
                u.update(self._override(ref, u))
                out.append(u)
            return out

        out = []
        for u in self.usages(target):
            t = {**u, "via": via, "through": f"{coord}:{ver['resolved']} ({target.repo})", "_depth": u["_depth"] + 1}
            if t["status"] in ("resolved", "managed"):
                t["status"] = "transitive"  # managed_by, if any, is the framework's own management
            if fw:  # name the framework this repo depends on, not one further down
                t["framework"] = fw
            t.update(self._override(ref, t))
            out.append(t)
        return out

    def _override(self, ref: PomRef, u: dict) -> dict:
        """The repo's own dependencyManagement overrides the version of a transitive dependency."""
        g, a = u["artifact"].split(":", 1)
        m = self.res.managed_dependency(ref, g, a)
        if not m["found"]:
            return {}
        out = {"declared": m["declared"], "resolved": m["resolved"],
               "status": version_status(m["resolved"], True), "managed_by": m["managed_by"]}
        if m["resolved"] is None:
            out["reason"] = f"undefined properties: {', '.join(m['missing'])}"
        else:
            out["reason"] = None
        return out


# -- per checkout -------------------------------------------------------------


def signals(refs: list[PomRef], res: Resolver) -> list[str]:
    hits = set()
    for ref in refs:
        f = ref.facts
        for d in f.get("dependencies", []) + f.get("dependencyManagement", []):
            g, a = d.get("groupId"), d.get("artifactId")
            if is_signal(g, a):
                v, _ = res.resolve(d.get("version"), ref) if d.get("version") else (None, [])
                hits.add(ga(g, a) + (f":{v}" if v else "") + f" ({ref.path})")
    return sorted(hits)


def checkout_summary(usages: list[dict]) -> dict:
    """Branch-level Spark summary from the effective usages of every pom of the checkout."""
    if not usages:
        return {"uses": "no"}
    versions = sorted({u["resolved"] for u in usages if u.get("resolved")})
    out: dict = {
        "uses": "yes",
        "via": sorted({u["via"] for u in usages}),
        "versions": versions,
        "scala": sorted({s for u in usages if (s := scala_version(u["artifact"]))}),
        "scopes": sorted({u.get("scope") or "compile" for u in usages}),
        "usages": usages,
    }
    fws = sorted({u["framework"] for u in usages if u.get("framework")})
    if fws:
        out["frameworks"] = fws
    if len(versions) > 1:
        out["version"], out["version_status"] = None, "conflict"
    elif not versions:
        out["version"], out["version_status"] = None, "unresolved"
    else:
        v = versions[0]
        out["version"] = v
        givers = [u for u in usages if u.get("resolved") == v]
        if is_range(v):
            out["version_status"] = "range"
        elif is_snapshot(v):
            out["version_status"] = "snapshot"
        else:
            statuses = {u["status"] for u in givers}
            # declared in the repo > managed by the repo > brought by a framework or library
            out["version_status"] = ("resolved" if "resolved" in statuses
                                     else "managed" if "managed" in statuses else "transitive")
    return out


def _dedup(items: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for it in items:
        it = {k: v for k, v in it.items() if v is not None or k in ("declared", "resolved")}
        seen.setdefault(json.dumps(it, sort_keys=True), it)
    return sorted(seen.values(), key=lambda u: (u["pom"], u["artifact"], json.dumps(u, sort_keys=True)))
