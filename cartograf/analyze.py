"""Analysis: a pure function over the stored facts (no network).

Reads `state["repos"]` (inventory + parsed pom facts) and (re)computes every
derived field: repo/branch kinds, framework links, Spark usage and version,
the `frameworks` section, the `review` list and `meta.counts`.

Framework poms read at release tags (`repos.<fw>.tags`) join the pom index, so
parents, BOMs and Spark versions of older framework releases resolve, but they
are not analyzed as usages themselves.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone

from . import spark
from .resolver import (
    PomRef,
    Resolver,
    compare_versions,
    ga,
    is_range,
    is_snapshot,
    version_status,
)

LINK_TYPES = ("parent", "bom", "dependency", "plugin")
TAG_PREFIX = "tag:"


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def recency_key(name: str, committed: str | None) -> tuple:
    """Sort key for branches: most recent commit first, undated last, ties by name."""
    ts = parse_ts(committed)
    return (ts is None, -(ts.timestamp() if ts else 0), name)


def _by_recency(r: dict, names) -> list[str]:
    branches = r.get("branches") or {}
    return sorted(names, key=lambda n: recency_key(n, (branches.get(n) or {}).get("committed_at")))


def compared_branches(r: dict) -> list[str]:
    """The branches whose versions are compared: the default branch and the most recently
    committed other branch (fewer when the repo has fewer)."""
    branches = r.get("branches") or {}
    default = [n for n, b in branches.items() if b.get("default")]
    others = _by_recency(r, [n for n, b in branches.items() if not b.get("default")])
    return default[:1] + others[:1]


def is_framework(repo_path: str, repo: dict, suffix: str) -> bool:
    slug = repo_path.rsplit("/", 1)[-1]
    return slug.endswith(suffix) or (repo.get("name") or "").endswith(suffix)


def root_pom(poms: list[dict]) -> dict | None:
    ok = [p for p in poms if "error" not in p]
    if not ok:
        return None
    for p in ok:
        if p["path"] == "pom.xml":
            return p
    return min(ok, key=lambda p: (p["path"].count("/"), p["path"]))


def analyze(state: dict) -> dict:
    meta = state.setdefault("meta", {})
    suffix = meta["suffix"]
    repos: dict = state.setdefault("repos", {})
    review: list[dict] = []

    fw_paths = {path for path, r in repos.items() if is_framework(path, r, suffix)}

    # -- pom index over everything we know,
    #    plus framework poms read at release tags
    refs: list[PomRef] = []
    refs_by_checkout: dict[tuple[str, str], list[PomRef]] = {}
    for path, r in sorted(repos.items()):
        checkouts = [(bname, b, bool(b.get("default"))) for bname, b in sorted((r.get("branches") or {}).items())]
        checkouts += [(TAG_PREFIX + tname, t, False) for tname, t in sorted((r.get("tags") or {}).items())]
        for cname, c, is_default in checkouts:
            lst = []
            for facts in c.get("poms") or []:
                if "error" in facts:
                    continue
                ref = PomRef(r["project_id"], path, cname, is_default, facts)
                refs.append(ref)
                lst.append(ref)
            refs_by_checkout[(path, cname)] = lst
    res = Resolver(refs)

    def fw_checkouts(fw: str) -> list[str]:
        r = repos[fw]
        return sorted(r.get("branches") or {}) + [TAG_PREFIX + t for t in sorted(r.get("tags") or {})]

    # -- framework artifacts
    owner: dict[str, str] = {}
    collisions: dict[str, set[str]] = defaultdict(set)
    for fw in sorted(fw_paths):
        for bname in fw_checkouts(fw):
            for ref in refs_by_checkout.get((fw, bname), []):
                a = ref.ga
                if a in owner and owner[a] != fw:
                    collisions[a].update({owner[a], fw})
                owner.setdefault(a, fw)
    for a, fws in sorted(collisions.items()):
        review.append({"type": "artifact_collision", "artifact": a, "frameworks": sorted(fws),
                       "detail": f"attributed to {owner[a]}"})

    # -- frameworks section
    frameworks: dict[str, dict] = {}
    for fw in sorted(fw_paths):
        r = repos[fw]
        branches = {}
        default_version = None
        for bname, b in sorted((r.get("branches") or {}).items()):
            rp = root_pom(b.get("poms") or [])
            v = None
            if rp is not None:
                v = res.effective_version(PomRef(r["project_id"], fw, bname, bool(b.get("default")), rp))
            branches[bname] = {"sha": b.get("sha"), "version": v}
            if b.get("default"):
                default_version = v
        latest_tag = r.get("latest_tag")
        reference = latest_tag or default_version
        frameworks[fw] = {
            "project_id": r["project_id"],
            "status": r.get("status", "active"),
            "branches": branches,
            "artifacts": sorted(a for a, o in owner.items() if o == fw),
            "version_default_branch": default_version,
            "latest_tag": latest_tag,
            "latest": reference,
            "used_by": [],
            "links_to": [],
        }
        if not any(b.get("maven") for b in (r.get("branches") or {}).values()):
            review.append({"type": "framework_without_pom", "repo": fw,
                           "detail": "repo name ends with the suffix but no pom.xml was found"})

    # -- per repo / branch
    sp = spark.SparkAnalyzer(res, owner, fw_paths)
    unresolved_parents: dict[str, dict] = {}
    version_gaps: dict[str, dict] = {}
    counts = defaultdict(int)

    for path, r in sorted(repos.items()):
        if r.get("status") == "gone":  # only in files written before the crawl dropped them; pruned
            r["kind"] = "gone"
            r.pop("uses", None)
            r.pop("spark", None)
            continue
        counts["repos_seen"] += 1
        is_fw = path in fw_paths
        any_maven = False
        any_link = False
        any_unknown = False
        if r.get("inventory_error"):
            review.append({"type": "inventory_error", "repo": path, "detail": r["inventory_error"]})
        uses: dict[str, dict[str, list[str]]] = defaultdict(dict)
        branch_spark: dict[str, dict] = {}

        for bname, b in sorted((r.get("branches") or {}).items()):
            if b.get("fetch_error"):
                item = {"type": "fetch_error", "repo": path, "branch": bname, "detail": b["fetch_error"]}
                if b.get("facts_sha"):
                    item["facts_sha"] = b["facts_sha"]  # analysis uses the facts of this older commit
                review.append(item)
            poms = b.get("poms") or []
            for p in poms:
                if "error" in p:
                    review.append({"type": "pom_error", "repo": path, "branch": bname,
                                   "pom": p["path"], "detail": p["error"]})
            if "maven" not in b:  # never read: the fetch failed and there are no earlier facts
                b["kind"] = "unknown"
                b.pop("framework_links", None)
                b["spark"] = branch_spark[bname] = {"uses": "unknown"}
                any_unknown = True
                continue
            if not b["maven"]:
                b["kind"] = "non-maven"
                b.pop("framework_links", None)
                b["spark"] = branch_spark[bname] = {"uses": "no"}
                continue
            any_maven = True
            links: list[dict] = []
            for ref in refs_by_checkout.get((path, bname), []):
                links.extend(_links_for_pom(ref, res, owner, frameworks, path))
                _collect_parent_problems(ref, res, unresolved_parents, version_gaps)
                if not is_fw:
                    w = _weak_signals(ref, owner, suffix)
                    if w:
                        review.append({"type": "weak_signal", "repo": path, "branch": bname,
                                       "pom": ref.path, "detail": w})
            links = _dedup_sorted(links)
            for lk in links:
                if lk["status"] in ("unresolved", "range", "snapshot"):
                    item = {"type": f"{lk['status']}_version", "repo": path, "branch": bname,
                            "pom": lk["pom"], "artifact": lk["artifact"],
                            "declared": lk.get("declared"), "link_type": lk["type"]}
                    if lk.get("reason"):
                        item["detail"] = lk["reason"]
                    if lk["status"] != "unresolved":
                        item["resolved"] = lk["resolved"]
                    review.append(item)
                uses[lk["framework"]].setdefault(bname, [])
                v = lk["resolved"] if lk["resolved"] is not None else "unresolved"
                if v not in uses[lk["framework"]][bname]:
                    uses[lk["framework"]][bname].append(v)
            b["framework_links"] = links
            checkout = refs_by_checkout.get((path, bname), [])
            bs = spark.checkout_summary([u for ref in checkout for u in sp.effective(ref)])
            sig = spark.signals(checkout, res)
            if sig:
                bs["signals"] = sig
            b["spark"] = branch_spark[bname] = bs
            review.extend(_spark_review(path, bname, bs))
            if links:
                any_link = True
                b["kind"] = "framework" if is_fw else "linked"
            else:
                b["kind"] = "framework" if is_fw else "adhoc"

        # repo-level summary
        rs = _repo_spark(r, branch_spark)
        r["spark"] = rs
        if rs["uses"] == "yes":
            counts["spark"] += 1
        elif rs["uses"] == "unknown":
            counts["spark_unknown"] += 1
        compared = compared_branches(r)
        multi = {br: v for br in compared if (v := branch_spark.get(br, {}).get("versions"))}
        if len(multi) > 1 and len({tuple(v) for v in multi.values()}) > 1:
            review.append({"type": "spark_branch_disagreement", "repo": path, "versions": multi})

        uses_sorted = {fw: {br: sorted(vs) for br, vs in sorted(m.items())} for fw, m in sorted(uses.items())}
        if uses_sorted:
            r["uses"] = uses_sorted
        else:
            r.pop("uses", None)
        for fw, per_branch in uses_sorted.items():
            pair = {br: vs for br, vs in per_branch.items() if br in compared}
            if len(pair) > 1 and len({tuple(v) for v in pair.values()}) > 1:
                review.append({"type": "branch_disagreement", "repo": path, "framework": fw,
                               "versions": pair})
            if fw in frameworks:
                frameworks[fw]["used_by"].append(path)
            if is_fw:
                frameworks[path]["links_to"].append(fw)

        if is_fw:
            r["kind"] = "framework"
            counts["frameworks"] += 1
        elif any_link:
            r["kind"] = "linked"
            counts["linked"] += 1
        elif any_maven:
            r["kind"] = "adhoc"
            counts["adhoc"] += 1
        elif any_unknown or (r.get("inventory_error") and not r.get("branches")):
            r["kind"] = "unknown"  # nothing read yet: pruned, read again by the next crawl
        else:
            r["kind"] = "non-maven"
            counts["non_maven"] += 1
        if any_maven:
            counts["maven"] += 1

    for fw in frameworks.values():
        fw["used_by"] = sorted(set(fw["used_by"]))
        fw["links_to"] = sorted(set(fw["links_to"]))
        if not fw["links_to"]:
            del fw["links_to"]

    # -- Spark per framework version (branches and release tags)
    for fw in sorted(fw_paths):
        by_version: dict[str, set[str]] = defaultdict(set)
        for cname in fw_checkouts(fw):
            c = (repos[fw].get("tags") or {}).get(cname[len(TAG_PREFIX):]) if cname.startswith(TAG_PREFIX) \
                else repos[fw]["branches"][cname]
            rp = root_pom(c.get("poms") or [])
            if rp is None:
                continue
            v = res.effective_version(PomRef(repos[fw]["project_id"], fw, cname, False, rp))
            versions = {u["resolved"] or "unresolved"
                        for ref in refs_by_checkout.get((fw, cname), []) for u in sp.effective(ref)}
            if v and versions:
                by_version[v] |= versions
        if by_version:
            frameworks[fw]["spark_versions"] = {v: sorted(s) for v, s in sorted(by_version.items())}

    # -- framework versions used but not in the crawl (the crawl then reads their release tags)
    missing: dict[str, set[str]] = defaultdict(set)
    for fw, vs in sp.missing.items():
        missing[fw] |= vs
    for path, r in repos.items():
        for b in (r.get("branches") or {}).values():
            for lk in b.get("framework_links") or []:
                v = lk.get("resolved")
                if v and lk["status"] in ("resolved", "managed") and lk["type"] != "inherited" \
                        and res.find(lk["artifact"], v) is None:
                    missing[lk["framework"]].add(v)
    for ref in refs:
        par = ref.facts.get("parent")
        if not par:
            continue
        _, problem = res.parent(ref)
        fw = owner.get(ga(par.get("groupId"), par.get("artifactId")))
        if fw and problem and problem["type"] == "parent_version_not_in_crawl":
            v, _ = res.resolve(par.get("version"), ref, own_only=True)
            if v and not is_range(v) and not is_snapshot(v):
                missing[fw].add(v)
    for fw, vs in sorted(missing.items()):
        if fw in frameworks and vs:
            frameworks[fw]["versions_not_in_crawl"] = sorted(vs)
            review.append({"type": "framework_version_not_in_crawl", "framework": fw, "versions": sorted(vs),
                           "detail": "used by repos, but no release tag with these versions was read"})

    for key, item in sorted(unresolved_parents.items()):
        item["poms"] = sorted(item["poms"])
        item["versions"] = sorted(item["versions"])
        item["count"] = len(item["poms"])
        review.append(item)
    for key, item in sorted(version_gaps.items()):
        item["poms"] = sorted(item["poms"])
        item["count"] = len(item["poms"])
        review.append(item)

    review.sort(key=lambda x: (x["type"], json.dumps(x, sort_keys=True)))
    state["frameworks"] = frameworks
    state["review"] = review
    review_counts: dict[str, int] = defaultdict(int)
    for item in review:
        review_counts[item["type"]] += 1
    meta["counts"] = {
        k: counts[k]
        for k in ("repos_seen", "maven", "non_maven", "frameworks", "linked", "adhoc", "spark", "spark_unknown")
    }
    meta["review_counts"] = dict(sorted(review_counts.items()))
    return state


# -- Spark ---------------------------------------------------------------------


def _spark_review(repo: str, branch: str, bs: dict) -> list[dict]:
    out = []
    if bs["uses"] == "yes":
        unresolved = [u for u in bs["usages"] if u.get("resolved") is None]
        if unresolved:
            out.append({"type": "spark_version_unresolved", "repo": repo, "branch": branch,
                        "artifacts": sorted({f"{u['pom']}: {u['artifact']}" for u in unresolved}),
                        "detail": "; ".join(sorted({u.get("reason") or "no version" for u in unresolved}))})
        if bs["version_status"] == "conflict":
            out.append({"type": "spark_version_conflict", "repo": repo, "branch": branch,
                        "versions": bs["versions"],
                        "detail": "; ".join(sorted({f"{u['pom']}: {u['artifact']} {u['resolved']} ({u['via']}"
                                                    + (f" {u['through']}" if u.get("through") else "") + ")"
                                                    for u in bs["usages"] if u.get("resolved")}))})
    elif bs.get("signals"):
        out.append({"type": "spark_signal", "repo": repo, "branch": branch, "detail": bs["signals"]})
    return out


def _repo_spark(r: dict, branch_spark: dict[str, dict]) -> dict:
    """Repo-level Spark summary. The reference branch is the default branch when it uses
    Spark, else the most recently committed other branch that does."""
    using = [br for br, s in branch_spark.items() if s["uses"] == "yes"]
    if not using:
        uses = "unknown" if any(s["uses"] == "unknown" for s in branch_spark.values()) or (
            r.get("inventory_error") and not r.get("branches")) else "no"
        out: dict = {"uses": uses}
    else:
        default = next((br for br, b in (r.get("branches") or {}).items() if b.get("default")), None)
        ref = default if default in using else _by_recency(r, using)[0]
        bs = branch_spark[ref]
        out = {
            "uses": "yes",
            "branch": ref,
            "version": bs["version"],
            "version_status": bs["version_status"],
            "via": sorted({v for br in using for v in branch_spark[br]["via"]}),
            "versions": {br: branch_spark[br]["versions"] for br in sorted(using)},
            "scala": sorted({s for br in using for s in branch_spark[br]["scala"]}),
        }
        fws = sorted({f for br in using for f in branch_spark[br].get("frameworks", [])})
        if fws:
            out["frameworks"] = fws
    sig = sorted({":".join(s.split(" (", 1)[0].split(":")[:2])
                  for bs in branch_spark.values() for s in bs.get("signals", [])})
    if sig:
        out["signals"] = sig
    return out


# -- link detection ------------------------------------------------------------


def _links_for_pom(ref: PomRef, res: Resolver, owner: dict, frameworks: dict, repo: str) -> list[dict]:
    links = _direct_links(ref, ref, res, owner, frameworks, exclude={repo})
    # Inherited links: only where the immediate parent lives in another repo
    # (modules of the same repo are covered by their in-repo parent's own links).
    chain, _ = res.chain(ref)
    if len(chain) > 1 and chain[1].repo != ref.repo:
        for anc in chain[1:]:
            for lk in _direct_links(anc, ref, res, owner, frameworks, exclude={repo, anc.repo}):
                lk["inherited_type"] = lk["type"]
                lk["type"] = "inherited"
                lk["via"] = f"{res.coords(anc)} ({anc.where()})"
                lk["pom"] = ref.path
                links.append(lk)
    return links


def _direct_links(decl: PomRef, ctx: PomRef, res: Resolver, owner: dict, frameworks: dict,
                  exclude: set[str]) -> list[dict]:
    """Framework links declared in `decl`, versions resolved in the context of `ctx`."""
    f = decl.facts
    out: list[dict] = []

    def add(kind: str, group, artifact, declared, resolved, missing, managed=None, reason=None):
        a = ga(group, artifact)
        fw = owner.get(a)
        if fw is None or fw in exclude:
            return
        status = version_status(resolved, managed is not None)
        lk = {
            "framework": fw,
            "artifact": a,
            "type": kind,
            "pom": decl.path,
            "declared": declared,
            "resolved": resolved,
            "status": status,
        }
        if managed:
            lk["managed_by"] = managed
        if resolved is None:
            lk["reason"] = reason or (
                f"undefined properties: {', '.join(missing)}" if missing else "no version declared"
            )
        latest = frameworks.get(fw, {}).get("latest")
        lk["framework_latest"] = latest
        if resolved is not None and latest and status in ("resolved", "managed", "snapshot"):
            cmp = compare_versions(resolved, latest)
            if cmp is not None:
                lk["behind"] = cmp < 0
        out.append(lk)

    par = f.get("parent")
    if par:
        v, miss = res.resolve(par.get("version"), decl, own_only=True)
        add("parent", par.get("groupId"), par.get("artifactId"), par.get("version"), v, miss)

    for d in f.get("dependencyManagement", []):
        if d.get("scope") == "import":
            v, miss = res.resolve(d.get("version"), ctx)
            add("bom", d.get("groupId"), d.get("artifactId"), d.get("version"), v, miss)

    for d in f.get("dependencies", []):
        g, a = d.get("groupId"), d.get("artifactId")
        if owner.get(ga(g, a)) in (None, *exclude):
            continue
        if d.get("version"):
            v, miss = res.resolve(d["version"], ctx)
            add("dependency", g, a, d["version"], v, miss)
        else:
            m = res.managed_dependency(ctx, g, a)
            if m["found"]:
                add("dependency", g, a, m["declared"], m["resolved"], m["missing"], managed=m["managed_by"])
            else:
                add("dependency", g, a, None, None, [], reason=m["reason"])

    for p in f.get("plugins", []) + f.get("pluginManagement", []):
        g, a = p.get("groupId"), p.get("artifactId")
        if owner.get(ga(g, a)) in (None, *exclude):
            continue
        if p.get("version"):
            v, miss = res.resolve(p["version"], ctx)
            add("plugin", g, a, p["version"], v, miss)
        else:
            m = res.managed_plugin(ctx, g, a)
            if m["found"]:
                add("plugin", g, a, m["declared"], m["resolved"], m["missing"], managed=m["managed_by"])
            else:
                add("plugin", g, a, None, None, [], reason=m["reason"])
    return out


def _dedup_sorted(links: list[dict]) -> list[dict]:
    seen = {}
    for lk in links:
        k = json.dumps(lk, sort_keys=True)
        seen.setdefault(k, lk)
    return sorted(seen.values(), key=lambda lk: (lk["framework"], lk["pom"], lk["type"], lk["artifact"],
                                                 json.dumps(lk, sort_keys=True)))


def _collect_parent_problems(ref: PomRef, res: Resolver, unresolved: dict, gaps: dict) -> None:
    _, problem = res.parent(ref)
    if not problem:
        return
    if problem["type"] == "unresolved_parent":
        key = problem["parent"]
        item = unresolved.setdefault(key, {"type": "unresolved_parent", "parent": key,
                                           "versions": set(), "poms": [],
                                           "detail": "parent not found in the crawl (external, e.g. Nexus)"})
        if problem.get("version"):
            item["versions"].add(problem["version"])
        item["poms"].append(ref.where())
    elif problem["type"] == "parent_version_not_in_crawl":
        key = problem["parent"]
        item = gaps.setdefault(key, {"type": "parent_version_not_in_crawl", "parent": key, "poms": [],
                                     "available": problem.get("available", []),
                                     "detail": problem.get("reason")
                                     or "parent coordinates are in the crawl but not at this version; "
                                        "inherited properties/management from it are not used"})
        item["poms"].append(ref.where())
    else:
        key = f"{problem['type']}:{ref.where()}"
        gaps.setdefault(key, {"type": problem["type"], "poms": [ref.where()]})


def _weak_signals(ref: PomRef, owner: dict, suffix: str) -> list[str]:
    s = suffix.lower()
    f = ref.facts
    hits: list[str] = []

    def check(label: str, g, a):
        coord = ga(g, a)
        if s in coord.lower() and coord not in owner:
            hits.append(f"{label} {coord}")

    check("own", f.get("groupId"), f.get("artifactId"))
    par = f.get("parent")
    if par:
        check("parent", par.get("groupId"), par.get("artifactId"))
    for d in f.get("dependencyManagement", []) + f.get("dependencies", []):
        check("dependency", d.get("groupId"), d.get("artifactId"))
    for p in f.get("plugins", []) + f.get("pluginManagement", []):
        check("plugin", p.get("groupId"), p.get("artifactId"))
    for u in f.get("urls", []):
        if s in u.lower():
            hits.append(f"url {u}")
    return sorted(set(hits))
