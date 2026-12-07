"""CLI glue: arguments, env, run crawl + analysis, write the state file, print a summary."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from . import FACTS_VERSION, store
from .analyze import analyze
from .crawl import (
    DEFAULT_EXCLUDE_BRANCHES,
    DEFAULT_EXCLUDE_POM_PATHS,
    CrawlConfig,
    crawl,
    fetch_tag_poms,
)
from .gitlab_client import AuthError, GitLabClient, GitLabError
from .progress import LogHandler
from .prune import prune

log = logging.getLogger("cartograf")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="cartography.py",
        description="Map Maven framework usage across GitLab repositories.",
    )
    ap.add_argument("--suffix", help="repo-name suffix that marks a framework (e.g. -framework)")
    ap.add_argument("--groups", help="comma-separated GitLab group IDs or full paths")
    ap.add_argument("--groups-file", type=Path, help="file with one group per line (# comments ok)")
    ap.add_argument("--url", help="GitLab base URL (default: $GITLAB_URL)")
    ap.add_argument("--output", type=Path, help=f"JSON state/output file (default: {store.DEFAULT_OUTPUT})")
    ap.add_argument("--extra-branches", type=int, metavar="N",
                    help="besides the default branch, read the N most recently committed other branches (default 3)")
    ap.add_argument("--exclude-branch", action="append", metavar="PATTERN", default=[],
                    help="extra branch glob to ignore (repeatable); defaults: " + ", ".join(DEFAULT_EXCLUDE_BRANCHES))
    ap.add_argument("--exclude-pom-path", action="append", metavar="PATTERN", default=[],
                    help="extra pom path glob to ignore (repeatable); defaults skip src/test, src/it, target")
    ap.add_argument("--workers", type=int, default=8, help="concurrent API requests (default 8)")
    ap.add_argument("--full", action="store_true", help="ignore stored SHAs and re-fetch everything")
    ap.add_argument("--analyze-only", action="store_true", help="no network: re-run analysis on stored facts")
    ap.add_argument("--dry-run", action="store_true", help="inventory + branch selection only; print what would be fetched")
    ap.add_argument("--no-tags", action="store_true",
                    help="do not read framework tags (latest version, and poms of the releases repos use)")
    ap.add_argument("--verbose", "-v", action="store_true")
    return ap


def read_groups(args: argparse.Namespace, meta: dict) -> list[str]:
    groups: list[str] = []
    if args.groups:
        groups += [g.strip() for g in args.groups.split(",") if g.strip()]
    if args.groups_file:
        for line in args.groups_file.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                groups.append(line)
    if not groups:
        groups = list(meta.get("groups") or [])
    return list(dict.fromkeys(groups))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
        handlers=[LogHandler(sys.stderr)],
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    output: Path = args.output or Path(store.DEFAULT_OUTPUT)
    if output.suffix.lower() in (".yaml", ".yml"):
        log.error("%s: the output is JSON only; pass a .json path (an old YAML file is not read: "
                  "run again with --suffix and --groups)",
                  output)
        return 2
    try:
        state = store.load(output) or {}
    except Exception as exc:
        log.error("cannot read %s: %s", output, exc)
        return 2
    meta = state.setdefault("meta", {})

    suffix = args.suffix or meta.get("suffix")
    if not suffix:
        log.error("--suffix is required (no suffix stored in %s)", output)
        return 2
    meta["suffix"] = suffix
    now = datetime.now().astimezone()

    if args.analyze_only:
        if not state.get("repos"):
            log.error("--analyze-only needs an existing %s with stored facts", output)
            return 2
        meta["generated_at"] = now.isoformat(timespec="seconds")
        dropped = analyze_and_prune(state)
        store.save(output, state)
        print_summary(state, None, output, dropped)
        return 0

    groups = read_groups(args, meta)
    if not groups:
        log.error("no groups given (--groups / --groups-file) and none stored in %s", output)
        return 2
    url = (args.url or os.environ.get("GITLAB_URL") or meta.get("gitlab_url") or "").rstrip("/")
    if not url:
        log.error("GitLab URL missing: pass --url or set GITLAB_URL")
        return 2
    token = os.environ.get("GITLAB_TOKEN", "")
    if not token:
        log.error("GITLAB_TOKEN is not set (personal access token with read_api scope)")
        return 2

    extra = args.extra_branches if args.extra_branches is not None else meta.get("extra_branches", 3)
    if extra < 0:
        log.error("--extra-branches must be 0 or more")
        return 2
    cfg = CrawlConfig(
        groups=groups,
        suffix=suffix,
        extra_branches=extra,
        exclude_branches=DEFAULT_EXCLUDE_BRANCHES + args.exclude_branch,
        exclude_pom_paths=DEFAULT_EXCLUDE_POM_PATHS + args.exclude_pom_path,
        workers=max(1, args.workers),
        full=args.full,
        fetch_tags=not args.no_tags,
    )
    client = GitLabClient(url, token, pool_size=cfg.workers)
    del token

    try:
        user = client.current_user()
        log.info("authenticated as %s on %s", user.get("username"), url)
        new_state, stats = crawl(client, state, cfg, dry_run=args.dry_run)
        if cfg.fetch_tags and not args.dry_run:
            new_state.setdefault("meta", {})["suffix"] = suffix
            read_used_releases(client, new_state, cfg, stats)
    except AuthError as exc:
        log.error("%s", exc)
        return 1
    except GitLabError as exc:
        log.error("GitLab error: %s", exc)
        return 1
    except KeyboardInterrupt:
        log.error("interrupted: %s left unchanged", output)
        return 130

    if stats.missing_groups:
        log.warning("groups not found or not accessible: %s", ", ".join(stats.missing_groups))

    if args.dry_run:
        for repo, branch, action in stats.plan:
            print(f"{action:6} {repo} @ {branch}")
        print(f"\n{stats.projects} projects, {stats.branches} branches selected: "
              f"{sum(1 for p in stats.plan if p[2] == 'fetch')} to fetch, {stats.reused} unchanged, "
              f"{stats.gone} gone. Nothing written.")
        return 0

    m = new_state.setdefault("meta", {})
    m.update(
        {
            "generated_at": now.isoformat(timespec="seconds"),
            "gitlab_url": url,
            "suffix": suffix,
            "groups": groups,
            "extra_branches": extra,
            "exclude_branches": cfg.exclude_branches,
            "exclude_pom_paths": cfg.exclude_pom_paths,
            "token_user": user.get("username"),
            "facts_version": FACTS_VERSION,
            "last_run": {
                "projects": stats.projects,
                "branches": stats.branches,
                "fetched": stats.fetched,
                "reused": stats.reused,
                "fetch_errors": stats.errors,
                "gone": stats.gone,
                "tags_fetched": stats.tags_fetched,
                "missing_groups": stats.missing_groups,
                "api_requests": client.request_count,
            },
        }
    )
    m.pop("branch_window_days", None)  # replaced by extra_branches
    dropped = analyze_and_prune(new_state)
    m["last_run"]["dropped"] = dropped
    store.save(output, new_state)
    print_summary(new_state, stats, output, dropped)
    return 0


def analyze_and_prune(state: dict) -> dict[str, int]:
    """Analyze, drop the repos the migration has no use for (see prune.py), and analyze
    again so the frameworks, the review list and the counts describe what is kept."""
    analyze(state)
    dropped = prune(state)
    if any(dropped.values()):
        analyze(state)
    return dropped


def read_used_releases(client, state: dict, cfg: CrawlConfig, stats, rounds: int = 3) -> None:
    """Read framework poms at the release tags repos use but no crawled branch has.

    A release read this way can itself point at older releases (its parent, other
    frameworks), hence a few rounds.
    """
    attempted: set[tuple[str, str]] = set()
    for _ in range(rounds):
        analyze(state)
        needed = {fw: f["versions_not_in_crawl"] for fw, f in (state.get("frameworks") or {}).items()
                  if f.get("versions_not_in_crawl")}
        if not needed or not fetch_tag_poms(client, state, needed, cfg, stats, attempted):
            return


def print_summary(state: dict, stats, output: Path, dropped: dict | None = None) -> None:
    meta = state["meta"]
    c = meta.get("counts", {})
    lines = [
        "",
        f"Wrote {output}",
        "Repos: {repos_seen} kept ({frameworks} frameworks, {linked} linked, {adhoc} adhoc)".format(
            **{k: c.get(k, 0) for k in ("repos_seen", "frameworks", "linked", "adhoc")},
        ),
    ]
    d = dropped or {}
    not_kept = [
        (d.get("no_spark", 0), "Maven repos without Spark"),
        (d.get("non_maven", 0), "non-Maven repos"),
        (d.get("unknown", 0), "not read yet (GitLab API errors)"),
        ((stats.gone if stats is not None else 0) + d.get("gone", 0), "no longer visible"),
    ]
    if any(n for n, _ in not_kept):
        lines.append("Not kept: " + ", ".join(f"{n} {what}" for n, what in not_kept if n))
    in_scope = sum(1 for r in (state.get("repos") or {}).values()
                   if (r.get("spark") or {}).get("uses") == "yes"
                   and (r.get("migration") or {}).get("in_scope") is True)
    lines.append(f"Spark: {c.get('spark', 0)} repos use Spark"
                 + (f", {c['spark_unknown']} unknown" if c.get("spark_unknown") else "")
                 + f"; {in_scope} of them in the migration scope")
    if stats is not None:
        lines.append(f"Branches: {stats.branches} selected, {stats.fetched} fetched, "
                     f"{stats.reused} unchanged (skipped), {stats.errors} errors; "
                     f"{stats.tags_fetched} framework release tags read")
    rc = meta.get("review_counts") or {}
    if rc:
        lines.append("Review: " + ", ".join(f"{k}={v}" for k, v in rc.items()))
    else:
        lines.append("Review: nothing flagged")
    print("\n".join(lines))
