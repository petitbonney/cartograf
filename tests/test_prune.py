from cartograf.analyze import analyze
from cartograf.prune import prune
from conftest import make_state, pom

SPARK = "org.apache.spark:spark-sql_2.12"


def run(repos: dict) -> tuple[dict, dict]:
    state = analyze(make_state(repos))
    dropped = prune(state)
    analyze(state)
    return state, dropped


def test_drops_non_maven_and_maven_without_spark():
    state, dropped = run({
        "grp/app": {"main": {"pom.xml": pom("app", g="a", v="1", deps=(f"{SPARK}:3.5.1",))}},
        "grp/plain": {"main": {"pom.xml": pom("plain", g="p", v="1")}},
        "grp/docs": {"main": None},
    })
    assert sorted(state["repos"]) == ["grp/app"]
    assert dropped == {"non_maven": 1, "no_spark": 1, "unknown": 0, "gone": 0}
    assert state["meta"]["counts"]["repos_seen"] == 1


def test_keeps_what_spark_repos_need():
    state, _ = run({
        # a corporate parent that only manages the Spark version: no Spark of its own
        "grp/corp-parent": {"main": {"pom.xml": pom("corp", g="c", v="7", packaging="pom",
                                                      props={"spark.version": "3.4.1"},
                                                      dm=(f"{SPARK}:${{spark.version}}",))}},
        # a framework without Spark that a Spark repo uses, and its own parent
        "grp/acme-framework": {"main": {"pom.xml": pom("acme", g="x", v="2", parent="c:base:1")}},
        "grp/base": {"main": {"pom.xml": pom("base", g="c", v="1", packaging="pom")}},
        "grp/app": {"main": {"pom.xml": pom("app", g="a", v="1", parent="c:corp:7",
                                            deps=(SPARK, "x:acme:2"))}},
        # used by nothing kept
        "grp/other-framework": {"main": {"pom.xml": pom("other", g="o", v="1")}},
        "grp/lib": {"main": {"pom.xml": pom("lib", g="l", v="1", deps=("o:other:1",))}},
    })
    assert sorted(state["repos"]) == ["grp/acme-framework", "grp/app", "grp/base", "grp/corp-parent"]
    app = state["repos"]["grp/app"]
    assert app["spark"]["version"] == "3.4.1"
    assert app["uses"] == {"grp/acme-framework": {"main": ["2"]}}
    assert sorted(state["frameworks"]) == ["grp/acme-framework"]


def test_keeps_spark_signals_and_drops_unknown_and_gone_repos():
    state = make_state({
        "grp/delta": {"main": {"pom.xml": pom("d", g="d", v="1", deps=("io.delta:delta-core_2.12:2.4.0",))}},
        "grp/unread": {"main": {"pom.xml": pom("u", g="u", v="1")}},
        "grp/half-read": {"main": {"pom.xml": pom("h", g="h", v="1")},
                          "dev": {"pom.xml": pom("h", g="h", v="2")}},
        "grp/old": {"main": {"pom.xml": pom("old", g="o", v="1")}},
        "grp/old-parent": {"main": {"pom.xml": pom("op", g="op", v="1", packaging="pom")}},
        "grp/app": {"main": {"pom.xml": pom("app", g="a", v="1", parent="op:op:1",
                                            deps=(f"{SPARK}:3.5.1",))}},
    })
    del state["repos"]["grp/unread"]["branches"]["main"]["maven"]  # fetch failed, nothing read yet
    del state["repos"]["grp/half-read"]["branches"]["dev"]["maven"]  # one branch read, no Spark there
    # gone repos, as files written before the crawl dropped them hold them: never kept,
    # not even with a decision or as the parent of a kept repo
    for path in ("grp/old", "grp/old-parent"):
        state["repos"][path]["status"] = "gone"
    state["repos"]["grp/old"]["migration"] = {"in_scope": False}
    analyze(state)
    assert state["repos"]["grp/unread"]["kind"] == "unknown"
    assert state["repos"]["grp/half-read"]["kind"] == "adhoc"
    assert state["repos"]["grp/half-read"]["spark"]["uses"] == "unknown"
    dropped = prune(state)
    assert sorted(state["repos"]) == ["grp/app", "grp/delta", "grp/half-read"]
    assert dropped == {"non_maven": 0, "no_spark": 0, "unknown": 1, "gone": 2}


def test_prune_is_idempotent():
    state, _ = run({
        "grp/app": {"main": {"pom.xml": pom("app", g="a", v="1", deps=(f"{SPARK}:3.5.1",))}},
        "grp/plain": {"main": {"pom.xml": pom("plain", g="p", v="1")}},
    })
    assert prune(state) == {"non_maven": 0, "no_spark": 0, "unknown": 0, "gone": 0}
