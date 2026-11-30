"""Pass 0 (inventory + branch selection), incremental fetch of pom facts, and
framework poms at the release tags that repos use."""

from __future__ import annotations

import fnmatch
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import FACTS_VERSION
from .analyze import is_framework
from .gitlab_client import AuthError, GitLabClient, GitLabError, NotFound
from .pom_parser import PomParseError, is_pom_path, parse_pom
from .progress import Progress
from .resolver import latest_tag_version, version_from_tag

log = logging.getLogger(__name__)

DEFAULT_EXCLUDE_BRANCHES = ["dependabot/*", "renovate/*", "renovate-*"]
# Test fixtures and build output, not real modules.
DEFAULT_EXCLUDE_POM_PATHS = [
    "src/test/*", "*/src/test/*",
    "src/it/*", "*/src/it/*",
    "target/*", "*/target/*",
    "node_modules/*", "*/node_modules/*",
]


@dataclass
class CrawlConfig:
    groups: list[str]
    suffix: str
    branch_window_days: int = 90
    exclude_branches: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE_BRANCHES))
    exclude_pom_paths: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE_POM_PATHS))
    workers: int = 8
    full: bool = False
    fetch_tags: bool = True


@dataclass
class CrawlStats:
    projects: int = 0
    branches: int = 0
    fetched: int = 0
    reused: int = 0
    errors: int = 0
    gone: int = 0
    tags_fetched: int = 0
    missing_groups: list[str] = field(default_factory=list)
    plan: list[tuple[str, str, str]] = field(default_factory=list)  # (repo, branch, action)


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def select_branches(
    branches: list[dict],
    default_branch: str | None,
    window_days: int,
    exclude: list[str],
    now: datetime,
) -> list[dict]:
    """Default branch + the most recently committed other branch (in window, not excluded)."""
    picked: list[dict] = []
    by_name = {b["name"]: b for b in branches}
    if default_branch in by_name:
        picked.append(_branch_info(by_name[default_branch], True))
    elif branches:
        log.warning("default branch %r not found among branches", default_branch)

    cutoff = now - timedelta(days=window_days)
    best, best_ts = None, None
    for b in branches:
        if b["name"] == default_branch:
            continue
        if any(fnmatch.fnmatchcase(b["name"], pat) for pat in exclude):
            continue
        ts = parse_ts((b.get("commit") or {}).get("committed_date"))
        if ts is None or ts < cutoff:
            continue
        if best_ts is None or ts > best_ts or (ts == best_ts and b["name"] < best["name"]):
            best, best_ts = b, ts
    if best is not None:
        picked.append(_branch_info(best, False))
    return picked


def _branch_info(b: dict, is_default: bool) -> dict:
    c = b.get("commit") or {}
    return {
        "name": b["name"],
        "sha": c.get("id"),
        "committed_at": c.get("committed_date"),
        "default": is_default,
    }


def _excluded_path(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


def fetch_branch(client: GitLabClient, project_id: int, sha: str, exclude_paths: list[str]) -> dict:
    """List pom.xml files at `sha` and parse each one. Returns {maven, poms}."""
    paths = sorted(
        item["path"]
        for item in client.tree(project_id, sha)
        if item.get("type") == "blob"
        and is_pom_path(item["path"])
        and not _excluded_path(item["path"], exclude_paths)
    )
    if not paths:
        return {"maven": False, "poms": []}
    poms = []
    for p in paths:
        try:
            facts = parse_pom(client.raw_file(project_id, p, sha), p)
        except PomParseError as exc:
            facts = {"path": p, "error": str(exc)}
        except NotFound:
            facts = {"path": p, "error": "file not found at this commit"}
        poms.append(facts)
    return {"maven": True, "poms": poms}


_FACT_KEYS = ("sha", "committed_at", "default", "maven", "poms", "facts_sha", "fetch_error")


def _facts_only(branch: dict) -> dict:
    """A stored branch without the fields the analysis derives (kind, framework_links)."""
    return {k: branch[k] for k in _FACT_KEYS if k in branch}


def inventory(client: GitLabClient, groups: list[str]) -> tuple[dict[int, dict], list[str]]:
    projects: dict[int, dict] = {}
    missing: list[str] = []
    with Progress("groups", total=len(groups)) as bar:
        for g in groups:
            try:
                n = 0
                for p in client.group_projects(g):
                    projects.setdefault(p["id"], p)
                    n += 1
                    if n % 20 == 0:
                        bar.set_note(f"{len(projects)} projects")
                log.debug("group %s: %d projects", g, n)
            except NotFound:
                missing.append(g)
                log.warning("group %s: not found or not accessible (404)", g)
            except GitLabError as exc:
                if exc.status == 403:
                    missing.append(g)
                    log.warning("group %s: access denied (403)", g)
                else:
                    raise
            bar.advance(note=f"{len(projects)} projects")
    return projects, missing


def crawl(
    client: GitLabClient,
    state: dict,
    cfg: CrawlConfig,
    now: datetime,
    dry_run: bool = False,
) -> tuple[dict, CrawlStats]:
    """Return a new state with fresh inventory and pom facts (derived fields untouched)."""
    stats = CrawlStats()
    old_repos: dict = state.get("repos") or {}
    old_by_id = {r["project_id"]: r for r in old_repos.values() if "project_id" in r}
    full = cfg.full or (state.get("meta") or {}).get("facts_version") != FACTS_VERSION

    projects, stats.missing_groups = inventory(client, cfg.groups)
    if cfg.groups and len(stats.missing_groups) == len(cfg.groups):
        raise AuthError("none of the groups is accessible: " + ", ".join(stats.missing_groups))
    stats.projects = len(projects)

    # -- branches (+ tags for frameworks), in parallel
    def list_branches(p: dict):
        try:
            return p["id"], client.branches(p["id"]), None
        except (NotFound, GitLabError) as exc:
            if isinstance(exc, AuthError):
                raise
            return p["id"], [], f"cannot list branches: {exc}"

    def list_tags(p: dict):
        try:
            return p["id"], latest_tag_version([t["name"] for t in client.tags(p["id"])])
        except (NotFound, GitLabError) as exc:
            if isinstance(exc, AuthError):
                raise
            log.warning("tags of %s: %s", p["path_with_namespace"], exc)
            return p["id"], None

    branch_lists: dict[int, tuple[list, str | None]] = {}
    tags: dict[int, str | None] = {}
    with ThreadPoolExecutor(max_workers=cfg.workers) as pool:
        futs = [pool.submit(list_branches, p) for p in projects.values()]
        if cfg.fetch_tags:
            futs += [
                pool.submit(list_tags, p)
                for p in projects.values()
                if is_framework(p["path_with_namespace"], p, cfg.suffix)
            ]
        label = "branches+tags" if cfg.fetch_tags else "branches"
        with Progress(label, total=len(futs)) as bar:
            for fut in as_completed(futs):
                res = fut.result()
                if len(res) == 3:
                    branch_lists[res[0]] = (res[1], res[2])
                else:
                    tags[res[0]] = res[1]
                bar.advance()

    # -- build new repo entries, decide fetch vs reuse
    new_repos: dict[str, dict] = {}
    jobs: list[tuple[str, dict, dict]] = []  # (repo path, project, branch info)
    for pid, p in sorted(projects.items(), key=lambda kv: kv[1]["path_with_namespace"]):
        path = p["path_with_namespace"]
        old = old_by_id.get(pid) or {}
        entry = {
            "project_id": pid,
            "name": p.get("name"),
            "web_url": p.get("web_url"),
            "default_branch": p.get("default_branch"),
            "status": "active",
            "branches": {},
        }
        if pid in tags:
            entry["latest_tag"] = tags[pid]
        elif old.get("latest_tag"):
            entry["latest_tag"] = old["latest_tag"]
        if old.get("migration"):
            # A decision made in the web UI, not a fact or a derived field: always kept.
            entry["migration"] = old["migration"]
        if old.get("tags") and not full and is_framework(path, p, cfg.suffix):
            # Release tags don't move: poms read at a tag are kept (see fetch_tag_poms).
            entry["tags"] = old["tags"]
        blist, err = branch_lists.get(pid, ([], None))
        old_branches = old.get("branches") or {}
        if err:
            # Branches unknown this run: keep last run's branches and facts rather than
            # losing the repo's framework links over one failed API call.
            entry["inventory_error"] = err
            entry["branches"] = {name: _facts_only(b) for name, b in sorted(old_branches.items())}
        if not blist and not err:
            entry["empty_repo"] = True
        selected = select_branches(
            blist, p.get("default_branch"), cfg.branch_window_days, cfg.exclude_branches, now
        )
        for b in selected:
            stats.branches += 1
            prev = old_branches.get(b["name"])
            entry["branches"][b["name"]] = {
                "sha": b["sha"],
                "committed_at": b["committed_at"],
                "default": b["default"],
            }
            if (
                not full
                and prev
                and prev.get("sha") == b["sha"]
                and not prev.get("fetch_error")
                and "maven" in prev
            ):
                entry["branches"][b["name"]]["maven"] = prev["maven"]
                entry["branches"][b["name"]]["poms"] = prev.get("poms") or []
                stats.reused += 1
                stats.plan.append((path, b["name"], "reuse"))
            else:
                jobs.append((path, p, b))
                stats.plan.append((path, b["name"], "fetch"))
        new_repos[path] = entry

    # -- repos that disappeared: keep, mark gone
    seen_ids = set(projects)
    for opath, o in sorted(old_repos.items()):
        if o.get("project_id") in seen_ids:
            continue
        g = dict(o)
        g["status"] = "gone"
        g.setdefault("gone_since", now.isoformat(timespec="seconds"))
        key = opath if opath not in new_repos else f"{opath} (gone #{o.get('project_id')})"
        new_repos[key] = g
        stats.gone += 1

    if dry_run:
        return {**state, "repos": new_repos}, stats

    # -- fetch changed branches
    def run(job):
        path, p, b = job
        try:
            return job, fetch_branch(client, p["id"], b["sha"], cfg.exclude_pom_paths), None
        except AuthError:
            raise
        except GitLabError as exc:
            return job, None, str(exc)

    with ThreadPoolExecutor(max_workers=cfg.workers) as pool, \
            Progress("poms", total=len(jobs)) as bar:
        if stats.reused:
            bar.set_note(f"{stats.reused} unchanged")
        futs = [pool.submit(run, j) for j in jobs]
        for fut in as_completed(futs):
            (path, p, b), result, err = fut.result()
            target = new_repos[path]["branches"][b["name"]]
            if err:
                target["fetch_error"] = err
                stats.errors += 1
                log.warning("%s@%s: %s", path, b["name"], err)
                # Keep the facts of the last commit that was read, if any, so the repo
                # keeps its framework links until the next run retries the fetch.
                prev = ((old_by_id.get(p["id"]) or {}).get("branches") or {}).get(b["name"])
                if prev and "maven" in prev:
                    target["maven"] = prev["maven"]
                    target["poms"] = prev.get("poms") or []
                    target["facts_sha"] = prev.get("facts_sha") or prev.get("sha")
            else:
                target.update(result)
                stats.fetched += 1
            notes = [f"{stats.reused} unchanged"] if stats.reused else []
            if stats.errors:
                notes.append(f"{stats.errors} errors")
            bar.advance(note=", ".join(notes))

    for r in new_repos.values():
        for b in (r.get("branches") or {}).values():
            if b.get("poms"):
                b["poms"] = sorted(b["poms"], key=lambda f: f["path"])

    new_state = dict(state)
    new_state["repos"] = new_repos
    return new_state, stats



def _tag_preference(name: str, version: str) -> tuple:
    return (name != f"v{version}", name != version, name)


def fetch_tag_poms(
    client: GitLabClient,
    state: dict,
    needed: dict[str, list[str]],
    cfg: CrawlConfig,
    stats: CrawlStats,
    attempted: set[tuple[str, str]],
) -> int:
    """Read framework poms at the release tags of `needed` versions ({framework path: [version]}).

    The analysis lists these versions (`frameworks.<fw>.versions_not_in_crawl`): repos use them,
    but no crawled branch has them. Each (framework, version) is tried once per run; the tag is
    found by name (`v1.2.3`, `1.2.3`, `name-1.2.3`, ...). Returns how many tags were read.
    """
    repos = state.get("repos") or {}
    jobs = []
    for fw, versions in sorted(needed.items()):
        r = repos.get(fw)
        if not r or r.get("status") == "gone":
            continue
        for v in versions:
            if (fw, v) not in attempted:
                attempted.add((fw, v))
                jobs.append((fw, r["project_id"], v))

    def run(job):
        """Returns (job, tag name, facts, note): facts None with a note when nothing was read."""
        fw, pid, v = job
        try:
            found = [t for t in client.tags(pid, search=v) if version_from_tag(t.get("name", "")) == v]
            if not found:
                return job, None, None, f"no release tag for version {v}"
            tag = min(found, key=lambda t: _tag_preference(t["name"], v))
            sha = (tag.get("commit") or {}).get("id")
            if (repos[fw].get("tags") or {}).get(tag["name"], {}).get("sha") == sha:
                return job, None, None, f"tag {tag['name']} was read, but its root pom is not version {v}"
            return job, tag["name"], {"sha": sha, "version": v,
                                      **fetch_branch(client, pid, sha, cfg.exclude_pom_paths)}, None
        except AuthError:
            raise
        except GitLabError as exc:
            stats.errors += 1
            return job, None, None, f"reading release {v}: {exc}"

    read = 0
    with ThreadPoolExecutor(max_workers=cfg.workers) as pool, \
            Progress("release poms", total=len(jobs)) as bar:
        for fut in as_completed([pool.submit(run, j) for j in jobs]):
            (fw, _, v), name, facts, note = fut.result()
            if facts is None:
                log.warning("%s: %s", fw, note)
            else:
                facts["poms"] = sorted(facts["poms"], key=lambda f: f["path"])
                tags = repos[fw].setdefault("tags", {})
                tags[name] = facts
                repos[fw]["tags"] = dict(sorted(tags.items()))
                read += 1
                log.debug("%s: read poms at tag %s", fw, name)
            bar.advance(note=f"{read} read")
    stats.tags_fetched += read
    return read
