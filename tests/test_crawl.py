import pytest

from cartograf import FACTS_VERSION
from cartograf.analyze import analyze
from cartograf.crawl import CrawlConfig, crawl, select_branches
from conftest import pom

RECENT = "2026-11-20T10:00:00.000+01:00"
OLD = "2026-01-01T10:00:00Z"


def b(name, date):
    return {"name": name, "commit": {"id": f"sha-{name}", "committed_date": date}}


BOTS = ["dependabot/*", "renovate/*", "renovate-*"]


def test_select_branches_default_plus_most_recent():
    branches = [b("main", OLD), b("develop", "2026-11-01T00:00:00Z"), b("feature/new", RECENT),
                b("renovate/foo", "2026-11-25T00:00:00Z"), b("dependabot/npm/x", "2026-11-25T00:00:00Z")]
    picked = select_branches(branches, "main", 1, BOTS)
    assert [(p["name"], p["default"]) for p in picked] == [("main", True), ("feature/new", False)]


def test_select_branches_several_newest_first():
    branches = [b("main", OLD), b("a", "2026-03-01T00:00:00Z"), b("b", RECENT),
                b("c", "2026-06-01T00:00:00Z"), b("d", "2026-02-01T00:00:00Z")]
    picked = select_branches(branches, "main", 3, [])
    assert [p["name"] for p in picked] == ["main", "b", "c", "a"]


def test_select_branches_no_age_limit():
    # Work never merged back: a branch untouched for years is still read.
    picked = select_branches([b("main", "2019-01-01T00:00:00Z"), b("dev-2023", "2023-05-01T00:00:00Z")],
                             "main", 3, [])
    assert [p["name"] for p in picked] == ["main", "dev-2023"]


def test_select_branches_skips_merged_and_same_commit():
    main = b("main", OLD)
    same = {"name": "copy-of-main", "commit": {"id": "sha-main", "committed_date": RECENT}}
    twin = {"name": "twin", "commit": {"id": "sha-b", "committed_date": RECENT}}
    merged = {**b("done", "2026-11-25T00:00:00Z"), "merged": True}
    picked = select_branches([main, same, b("b", RECENT), twin, merged, b("old", "2025-01-01T00:00:00Z")],
                             "main", 3, [])
    assert [p["name"] for p in picked] == ["main", "b", "old"]


def test_select_branches_undated_last_and_zero_extra():
    undated = {"name": "x", "commit": {"id": "sha-x"}}
    picked = select_branches([b("main", OLD), undated, b("y", OLD)], "main", 3, [])
    assert [p["name"] for p in picked] == ["main", "y", "x"]
    assert [p["name"] for p in select_branches([b("main", OLD), b("y", OLD)], "main", 0, [])] == ["main"]


def test_select_branches_empty():
    assert select_branches([], "main", 3, []) == []


def cfg(**kw):
    return CrawlConfig(groups=["grp"], suffix="-framework", workers=2, **kw)


def seed(fake):
    fake.add_project("grp", 1, "grp/acme-framework",
                     {"main": ("f1", RECENT, {"pom.xml": pom("acme-parent", g="fw", v="3.5.0", packaging="pom")})},
                     tags=["v3.4.0", "v3.5.0"])
    fake.add_project("grp", 2, "grp/svc", {
        "main": ("s1", RECENT, {"pom.xml": pom("svc", g="s", v="1", parent="fw:acme-parent:3.5.0"),
                                "src/test/resources/pom.xml": pom("fixture", g="t", v="1"),
                                "README.md": "hi"}),
    })
    fake.add_project("grp", 3, "grp/docs", {"main": ("d1", RECENT, {"README.md": "docs"})})
    fake.add_project("grp", 4, "grp/empty", {})


def run(fake, state, **kw):
    new, stats = crawl(fake, state, cfg(**kw))
    new.setdefault("meta", {}).update({"suffix": "-framework", "facts_version": FACTS_VERSION})
    return analyze(new), stats


def test_first_run_then_incremental_skip(fake_gitlab):
    seed(fake_gitlab)
    state, stats = run(fake_gitlab, {})
    assert stats.fetched == 3 and stats.reused == 0
    repos = state["repos"]
    assert repos["grp/svc"]["kind"] == "linked"
    assert [p["path"] for p in repos["grp/svc"]["branches"]["main"]["poms"]] == ["pom.xml"]  # test fixture skipped
    assert repos["grp/docs"]["kind"] == "non-maven"
    assert repos["grp/docs"]["branches"]["main"]["maven"] is False
    assert repos["grp/empty"]["kind"] == "non-maven" and repos["grp/empty"]["empty_repo"] is True
    assert repos["grp/acme-framework"]["latest_tag"] == "3.5.0"

    # Second run, nothing changed: no tree / raw calls at all (non-maven included).
    fake_gitlab.calls.clear()
    state2, stats2 = run(fake_gitlab, state)
    assert stats2.fetched == 0 and stats2.reused == 3
    assert fake_gitlab.calls == []
    assert state2["repos"]["grp/svc"]["branches"] == state["repos"]["grp/svc"]["branches"]

    # One repo gets a new commit: only that one is fetched.
    fake_gitlab.set_branches(2, {
        "main": ("s2", RECENT, {"pom.xml": pom("svc", g="s", v="2", deps=("fw:acme-parent:3.4.0",))}),
    })
    fake_gitlab.calls.clear()
    state3, stats3 = run(fake_gitlab, state2)
    assert stats3.fetched == 1 and stats3.reused == 2
    assert {c[1] for c in fake_gitlab.calls} == {2}
    [lk] = state3["repos"]["grp/svc"]["branches"]["main"]["framework_links"]
    assert lk["resolved"] == "3.4.0" and lk["behind"] is True

    # --full ignores stored SHAs.
    _, stats4 = run(fake_gitlab, state3, full=True)
    assert stats4.fetched == 3


def test_gone_repos_are_dropped_and_counted(fake_gitlab):
    seed(fake_gitlab)
    state, _ = run(fake_gitlab, {})
    fake_gitlab.groups["grp"] = [p for p in fake_gitlab.groups["grp"] if p["id"] != 2]
    state2, stats = run(fake_gitlab, state)
    assert "grp/svc" not in state2["repos"]
    assert "gone" not in state2["meta"]["counts"]
    assert stats.gone == 1
    _, stats3 = run(fake_gitlab, state2)
    assert stats3.gone == 0  # counted once, on the run that finds it gone


def test_renamed_repo_keyed_by_project_id(fake_gitlab):
    seed(fake_gitlab)
    state, _ = run(fake_gitlab, {})
    for p in fake_gitlab.groups["grp"]:
        if p["id"] == 2:
            p["path_with_namespace"] = "grp/svc-renamed"
    fake_gitlab.calls.clear()
    state2, stats = run(fake_gitlab, state)
    assert "grp/svc" not in state2["repos"]
    assert state2["repos"]["grp/svc-renamed"]["kind"] == "linked"
    assert stats.fetched == 0  # same project ID, same SHA: reused


def test_fetch_error_is_recorded_and_retried(fake_gitlab):
    from cartograf.gitlab_client import GitLabError
    seed(fake_gitlab)
    orig = fake_gitlab.tree

    def broken(pid, ref):
        if pid == 2:
            raise GitLabError("HTTP 500", 500)
        return orig(pid, ref)

    fake_gitlab.tree = broken
    state, stats = run(fake_gitlab, {})
    assert stats.errors == 1
    assert "fetch_error" in state["repos"]["grp/svc"]["branches"]["main"]
    assert any(r["type"] == "fetch_error" for r in state["review"])
    # Nothing is known about the repo yet: unknown, not non-maven.
    assert state["repos"]["grp/svc"]["branches"]["main"]["kind"] == "unknown"
    assert state["repos"]["grp/svc"]["kind"] == "unknown"
    fake_gitlab.tree = orig
    state2, stats2 = run(fake_gitlab, state)
    assert stats2.fetched == 1
    assert "fetch_error" not in state2["repos"]["grp/svc"]["branches"]["main"]


def test_fetch_error_keeps_previous_facts(fake_gitlab):
    from cartograf.gitlab_client import GitLabError
    seed(fake_gitlab)
    state, _ = run(fake_gitlab, {})
    old_poms = state["repos"]["grp/svc"]["branches"]["main"]["poms"]

    # New commit, and its fetch fails: the facts of the previous commit are kept.
    fake_gitlab.set_branches(2, {"main": ("s2", RECENT, {"pom.xml": pom("svc", g="s", v="2")})})
    orig = fake_gitlab.tree

    def broken(pid, ref):
        if pid == 2:
            raise GitLabError("HTTP 500", 500)
        return orig(pid, ref)

    fake_gitlab.tree = broken
    state2, stats2 = run(fake_gitlab, state)
    b = state2["repos"]["grp/svc"]["branches"]["main"]
    assert stats2.errors == 1
    assert b["sha"] == "s2" and b["facts_sha"] == "s1" and "fetch_error" in b
    assert b["maven"] is True and b["poms"] == old_poms
    assert state2["repos"]["grp/svc"]["kind"] == "linked"
    assert "grp/svc" in state2["frameworks"]["grp/acme-framework"]["used_by"]
    [err] = [r for r in state2["review"] if r["type"] == "fetch_error"]
    assert err["repo"] == "grp/svc" and err["facts_sha"] == "s1"

    # Still failing: still the facts of the last commit that was read.
    state3, _ = run(fake_gitlab, state2)
    assert state3["repos"]["grp/svc"]["branches"]["main"]["facts_sha"] == "s1"

    # Fixed: fresh facts, no leftover markers.
    fake_gitlab.tree = orig
    state4, stats4 = run(fake_gitlab, state3)
    b4 = state4["repos"]["grp/svc"]["branches"]["main"]
    assert stats4.fetched == 1
    assert "fetch_error" not in b4 and "facts_sha" not in b4
    assert state4["repos"]["grp/svc"]["kind"] == "adhoc"  # the new pom has no framework parent


def test_branch_listing_error_keeps_previous_branches(fake_gitlab):
    from cartograf.gitlab_client import GitLabError
    seed(fake_gitlab)
    state, _ = run(fake_gitlab, {})
    orig = fake_gitlab.branches

    def broken(pid):
        if pid == 2:
            raise GitLabError("HTTP 502", 502)
        return orig(pid)

    fake_gitlab.branches = broken
    state2, stats2 = run(fake_gitlab, state)
    svc = state2["repos"]["grp/svc"]
    assert "cannot list branches" in svc["inventory_error"]
    assert svc["branches"]["main"]["poms"] == state["repos"]["grp/svc"]["branches"]["main"]["poms"]
    assert svc["kind"] == "linked"
    assert stats2.branches == 2  # kept branches are not counted as selected
    assert [r["repo"] for r in state2["review"] if r["type"] == "inventory_error"] == ["grp/svc"]

    # Nothing to fall back on: unknown.
    state3, _ = run(fake_gitlab, {})
    assert state3["repos"]["grp/svc"]["kind"] == "unknown"
    assert state3["repos"]["grp/svc"]["branches"] == {}

    fake_gitlab.branches = orig
    state4, _ = run(fake_gitlab, state2)
    assert "inventory_error" not in state4["repos"]["grp/svc"]
    assert state4["repos"]["grp/svc"]["kind"] == "linked"


def test_missing_group_listed(fake_gitlab):
    seed(fake_gitlab)
    new, stats = crawl(fake_gitlab, {}, CrawlConfig(groups=["grp", "nope"], suffix="-framework"))
    assert stats.missing_groups == ["nope"]


def test_all_groups_missing_fails(fake_gitlab):
    from cartograf.gitlab_client import AuthError
    with pytest.raises(AuthError):
        crawl(fake_gitlab, {}, CrawlConfig(groups=["nope"], suffix="-framework"))


def test_dry_run_fetches_nothing(fake_gitlab):
    seed(fake_gitlab)
    _, stats = crawl(fake_gitlab, {}, cfg(), dry_run=True)
    assert fake_gitlab.calls == []
    assert sorted(a for _, _, a in stats.plan) == ["fetch", "fetch", "fetch"]


def test_used_framework_releases_are_read_at_their_tags(fake_gitlab):
    from cartograf.cli import read_used_releases

    seed(fake_gitlab)
    fake_gitlab.tag_data[1] = ["v3.5.0"]
    fake_gitlab.add_tag(1, "v3.4.0", "t340", {
        "pom.xml": pom("acme-parent", g="fw", v="3.4.0", packaging="pom",
                       props={"spark.version": "3.3.2"}, dm=("org.apache.spark:spark-core_2.12:${spark.version}",)),
    })
    fake_gitlab.add_project("grp", 5, "grp/job", {
        "main": ("j1", RECENT, {"pom.xml": pom("job", g="j", v="1", parent="fw:acme-parent:3.4.0",
                                               deps=("org.apache.spark:spark-core_2.12",))}),
    })
    fake_gitlab.add_project("grp", 6, "grp/ancient", {
        "main": ("a1", RECENT, {"pom.xml": pom("anc", g="a", v="1", parent="fw:acme-parent:2.0.0")}),
    })
    c = cfg()
    state, stats = crawl(fake_gitlab, {}, c)
    state["meta"] = {"suffix": "-framework", "facts_version": FACTS_VERSION}
    read_used_releases(fake_gitlab, state, c, stats)
    analyze(state)

    fw = state["repos"]["grp/acme-framework"]
    assert set(fw["tags"]) == {"v3.4.0"}
    assert fw["tags"]["v3.4.0"]["sha"] == "t340" and fw["tags"]["v3.4.0"]["version"] == "3.4.0"
    assert stats.tags_fetched == 1
    assert state["repos"]["grp/job"]["spark"]["version"] == "3.3.2"
    assert state["frameworks"]["grp/acme-framework"]["versions_not_in_crawl"] == ["2.0.0"]
    assert ("tags", 1, "2.0.0") in fake_gitlab.calls  # searched once, no such tag
    assert fake_gitlab.calls.count(("tags", 1, "2.0.0")) == 1

    # Next run: the tag's poms are kept, nothing is read again for 3.4.0.
    fake_gitlab.calls.clear()
    state2, stats2 = crawl(fake_gitlab, state, c)
    read_used_releases(fake_gitlab, state2, c, stats2)
    assert state2["repos"]["grp/acme-framework"]["tags"] == fw["tags"]
    assert ("tags", 1, "3.4.0") not in fake_gitlab.calls
    assert stats2.tags_fetched == 0

    # --full drops stored tags; they are read again when still needed.
    state3, stats3 = crawl(fake_gitlab, state2, cfg(full=True))
    assert "tags" not in state3["repos"]["grp/acme-framework"]
    read_used_releases(fake_gitlab, state3, c, stats3)
    assert stats3.tags_fetched == 1


def test_migration_flags_survive_crawls_and_renames(fake_gitlab):
    seed(fake_gitlab)
    state, _ = run(fake_gitlab, {})
    flag = {"in_scope": False, "reason": "decommissioned", "updated_at": "2026-11-30T10:00:00+01:00"}
    state["repos"]["grp/svc"]["migration"] = flag
    state["repos"]["grp/docs"]["migration"] = flag

    state2, _ = run(fake_gitlab, state, full=True)
    assert state2["repos"]["grp/svc"]["migration"] == flag

    for p in fake_gitlab.groups["grp"]:
        if p["id"] == 2:
            p["path_with_namespace"] = "grp/svc-renamed"
    fake_gitlab.groups["grp"] = [p for p in fake_gitlab.groups["grp"] if p["id"] != 3]  # docs goes away
    state3, _ = run(fake_gitlab, state2)
    assert state3["repos"]["grp/svc-renamed"]["migration"] == flag
    assert "grp/docs" not in state3["repos"]  # gone: dropped, its decision with it
    assert "migration" not in state3["repos"]["grp/acme-framework"]
