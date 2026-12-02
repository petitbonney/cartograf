"""Generate web/public/sample.json: a fictional cartography output for the web UI demo.

Runs the real CLI (crawl + analysis) against an in-memory fake GitLab, twice, so
the output shows what the second run does with the first run's facts (failed fetches
keep them; a repo no longer visible is dropped) and repos put in and taken out of the
Spark migration between the runs (the second run keeps the flags). All names are made up.

    python web/scripts/make_sample.py        (from the repository root, with requirements.txt and requirements-dev.txt installed)
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from cartograf import cli  # noqa: E402
from cartograf.gitlab_client import GitLabError  # noqa: E402
from conftest import FakeGitLab, pom  # noqa: E402

NOW = datetime(2026, 11, 20, 9, 30, tzinfo=timezone(timedelta(hours=1)))
OUT = ROOT / "web" / "public" / "sample.json"
GROUPS = "platform,payments,web,data,archive"


def ago(days: int) -> str:
    return (NOW - timedelta(days=days)).isoformat(timespec="seconds")


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


class SampleGitLab(FakeGitLab):
    url = "https://gitlab.example.com"

    def __init__(self):
        super().__init__()
        self.broken: set[int] = set()  # project ids whose tree listing fails
        self.broken_shas: set[str] = set()  # commits whose tree listing fails
        self.broken_branches: set[int] = set()  # project ids whose branch listing fails

    def add_project(self, group, pid, path, branches, default="main", tags=None):
        super().add_project(group, pid, path, branches, default, tags)
        self.groups[group][-1]["web_url"] = f"{self.url}/{path}"

    def tree(self, pid, ref):
        if pid in self.broken or ref in self.broken_shas:
            raise GitLabError("500 Internal Server Error on repository/tree", 500)
        return super().tree(pid, ref)

    def branches(self, pid):
        if pid in self.broken_branches:
            raise GitLabError("502 Bad Gateway on repository/branches", 502)
        return super().branches(pid)

    def current_user(self):
        return {"username": "demo-reader"}


# -- frameworks -------------------------------------------------------------------

# The Spark version each acme release brings (acme-core uses Spark).
ACME_SPARK = {"3.3.0": "3.3.2", "3.4.0": "3.4.1", "3.5.0": "3.5.1", "3.6.0-SNAPSHOT": "3.5.3"}


def acme(v: str) -> dict:
    parent = f"com.acme.platform:acme-parent:{v}"
    managed = ("com.acme.platform:acme-core:${acme.version}",
               "com.acme.platform:acme-web:${acme.version}")
    return {
        "pom.xml": pom("acme-parent", g="com.acme.platform", v=v, packaging="pom",
                       modules=("acme-bom", "acme-core", "acme-web"),
                       props={"acme.version": v, "spark.version": ACME_SPARK[v]}, dm=managed),
        "acme-bom/pom.xml": pom("acme-bom", parent=parent, packaging="pom", dm=managed),
        "acme-core/pom.xml": pom("acme-core", parent=parent,
                                 deps=(f"{SPARK}-sql_2.12:${{spark.version}}:provided",)),
        "acme-web/pom.xml": pom("acme-web", parent=parent, deps=("com.acme.platform:acme-core",)),
    }


def messaging(v: str, acme_v: str) -> dict:
    return {"pom.xml": pom("messaging-starter", g="com.acme.messaging", v=v,
                           parent=f"com.acme.platform:acme-parent:{acme_v}",
                           deps=("com.acme.platform:acme-core",))}


def etl(v: str, spark: str) -> dict:
    """A Spark framework: Spark is provided by the cluster, its version set by a property."""
    return {"pom.xml": pom("etl-core", g="com.acme.data", v=v, props={"spark.version": spark},
                           deps=(f"{SPARK}-core_2.12:${{spark.version}}:provided",
                                 f"{SPARK}-sql_2.12:${{spark.version}}:provided"))}


SPARK = "org.apache.spark:spark"


def app(a: str, g: str = "com.acme.apps", v: str = "1.0.0", **kw) -> dict:
    return {"pom.xml": pom(a, g=g, v=v, **kw)}


SPRING = "org.springframework.boot:spring-boot-starter-parent:3.3.5"
CORP = "com.acme:corp-parent:12"
ACME_PARENT = "com.acme.platform:acme-parent"


def seed(gl: SampleGitLab, first_run: bool) -> None:
    pid = iter(range(1001, 2000))

    def add(group, path, branches, pid_=None, **kw) -> int:
        project_id = pid_ or next(pid)
        gl.add_project(group, project_id, path, branches, **kw)
        return project_id

    # frameworks, with older releases readable at their tags
    acme_id = add("platform", "platform/acme-framework", {
        "main": ("a1f3c9e", ago(6), acme("3.5.0")),
        "develop": ("a7d02b4", ago(1), acme("3.6.0-SNAPSHOT")),
    }, tags=["v3.5.0"])
    gl.add_tag(acme_id, "v3.3.0", "a330000", acme("3.3.0"))
    gl.add_tag(acme_id, "v3.4.0", "a340000", acme("3.4.0"))
    msg_id = add("platform", "platform/messaging-framework", {
        "main": ("m42be10", ago(12), messaging("2.2.1", "3.5.0")),
    }, tags=["v2.2.1"])
    gl.add_tag(msg_id, "v2.1.0", "m210000", messaging("2.1.0", "3.4.0"))
    gl.add_tag(msg_id, "v2.2.0", "m220000", messaging("2.2.0", "3.5.0"))
    build_id = add("platform", "platform/build-framework", {
        "main": ("b9c1d77", ago(40), app("acme-maven-plugin", g="com.acme.build", v="1.8.0",
                                         packaging="maven-plugin")),
    }, tags=["v1.8.0"])
    gl.add_tag(build_id, "v1.7.0", "b170000", app("acme-maven-plugin", g="com.acme.build", v="1.7.0",
                                                  packaging="maven-plugin"))
    etl_id = add("data", "data/etl-framework", {
        "main": ("e0a4f21", ago(3), etl("0.9.3", "3.5.1")),
    }, tags=["v0.9.3"])
    gl.add_tag(etl_id, "v0.9.1", "e0a4091", etl("0.9.1", "3.3.2"))

    # a shared corporate parent (not a framework) that pulls frameworks in for its children
    add("platform", "platform/corp-parent", {
        "main": ("c12aa00", ago(150), app("corp-parent", g="com.acme", v="12", packaging="pom",
                                          dm=("com.acme.platform:acme-bom:3.4.0:import:pom",),
                                          plugin_mgmt=("com.acme.build:acme-maven-plugin:1.7.0",))),
    })
    add("platform", "platform/docs-site", {"main": ("d0c5000", ago(20), {"mkdocs.yml": "site"})})

    # payments
    add("payments", "payments/payment-api", {
        "main": ("p1a0001", ago(2), app("payment-api", parent=f"{ACME_PARENT}:3.5.0",
                                        deps=("com.acme.platform:acme-core", "com.acme.platform:acme-web"))),
        "feature/sca-v2": ("p1a0002", ago(9), app("payment-api", parent=f"{ACME_PARENT}:3.4.0",
                                                   deps=("com.acme.platform:acme-core",))),
    })
    add("payments", "payments/ledger", {
        "main": ("l3d6e01", ago(30), app("ledger", parent=f"{ACME_PARENT}:3.4.0",
                                         deps=("com.acme.platform:acme-core",))),
    })
    add("payments", "payments/invoicing", {
        "main": ("i7v0c01", ago(5), app("invoicing", parent=f"{ACME_PARENT}:3.5.0",
                                        deps=("com.acme.platform:acme-core",))),
    })
    add("payments", "payments/refunds", {
        "main": ("r3f0d01", ago(8), app("refunds", parent=SPRING,
                                        props={"messaging.version": "2.2.0"},
                                        dm=("com.acme.platform:acme-bom:3.5.0:import:pom",),
                                        deps=("com.acme.platform:acme-core",
                                              "com.acme.messaging:messaging-starter:${messaging.version}"))),
    })
    add("payments", "payments/notifications", {
        "main": ("n0t1f01", ago(15), app("notifications", parent=f"{ACME_PARENT}:3.5.0",
                                         deps=("com.acme.messaging:messaging-starter:2.2.1",))),
        "develop": ("n0t1f02", ago(4), app("notifications", parent=f"{ACME_PARENT}:3.5.0",
                                           deps=("com.acme.messaging:messaging-starter:2.1.0",))),
    })
    add("payments", "payments/fraud-scoring", {
        "main": ("f4a0d01", ago(22), app("fraud-scoring",
                                         deps=("com.acme.platform:acme-core:${acme.version}",
                                               "com.datastax.spark:spark-cassandra-connector_2.12:3.4.1"))),
    })
    if first_run:
        add("payments", "payments/old-gateway", {
            "main": ("o1d0001", ago(400), app("old-gateway", parent=f"{ACME_PARENT}:3.3.0",
                                              deps=("com.acme.platform:acme-core",))),
        }, pid_=1999)  # fixed id so the other repos keep theirs on the second run; gone (dropped) on it

    # web
    add("web", "web/storefront", {
        "main": ("s7f0001", ago(1), {
            "pom.xml": pom("storefront", g="com.acme.web", v="4.2.0", parent=CORP, packaging="pom",
                           modules=("storefront-ui",)),
            "storefront-ui/pom.xml": pom("storefront-ui", parent="com.acme.web:storefront:4.2.0",
                                         deps=("com.acme.platform:acme-web",)),
        }),
    })
    add("web", "web/checkout", {
        "main": ("c4e0001", ago(11), app("checkout", g="com.acme.web", parent=CORP,
                                         deps=("com.acme.platform:acme-web:[3.0,4.0)",))),
    })
    add("web", "web/search", {
        "main": ("s3a0001", ago(60), app("search", g="com.acme.web", parent=f"{ACME_PARENT}:3.3.0")),
    })
    add("web", "web/gateway", {
        "main": ("g4t0001", ago(14), app("gateway", g="com.acme.web", parent=SPRING)),
    })
    add("web", "web/media-service", {
        # new commit on the second run, whose fetch fails
        "main": ("m3d0001" if first_run else "m3d0002", ago(2), app("media-service", g="com.acme.web",
                                                                    parent=f"{ACME_PARENT}:3.5.0",
                                                                    deps=("com.acme.platform:acme-core",))),
    })
    if not first_run:  # appears on the second run: main has no Spark, the other branch's fetch fails
        add("web", "web/analytics-proxy", {
            "main": ("a9x0001", ago(6), app("analytics-proxy", g="com.acme.web", parent=SPRING)),
            "feature/edge-cache": ("a9x0002", ago(1), app("analytics-proxy", g="com.acme.web",
                                                          parent=f"{ACME_PARENT}:3.5.0")),
        }, pid_=1998)
    add("web", "web/cms", {"main": ("c0m5001", ago(3), {"package.json": "{}"})})
    add("web", "web/landing", {"main": ("l4n0001", ago(70), {"index.html": "<html/>"})})

    # data
    add("data", "data/ingest", {
        "main": ("i9e0001", ago(4), app("ingest", g="com.acme.data", deps=("com.acme.data:etl-core:0.9.3",),
                                        plugins=("com.acme.build:acme-maven-plugin:1.8.0",))),
    })
    add("data", "data/warehouse-sync", {
        "main": ("w4h0001", ago(19), app("warehouse-sync", g="com.acme.data",
                                         deps=("com.acme.data:etl-core:0.9.1",))),
    })
    add("data", "data/reporting", {
        "main": ("r9p0001", ago(6), app("reporting", g="com.acme.data",
                                        deps=("com.acme.data:etl-core:1.0.0-SNAPSHOT",))),
    })
    add("data", "data/legacy-batch", {
        "main": ("l9b0001", ago(300), app("legacy-batch", g="com.acme.data",
                                          deps=("com.acme.legacy:old-framework-utils:1.0",
                                                f"{SPARK}-core_2.11:2.4.8:provided",
                                                "org.apache.commons:commons-lang3:3.14.0"))),
    })
    add("data", "data/streaming-jobs", {
        "main": ("s5j0001", ago(9), app("streaming-jobs", g="com.acme.data", props={"spark.version": "3.4.1"},
                                        deps=(f"{SPARK}-sql_2.12:${{spark.version}}:provided",
                                              f"{SPARK}-streaming_2.12:${{spark.version}}:provided",
                                              "io.delta:delta-core_2.12:2.4.0"))),
        "feature/spark-3.5": ("s5j0002", ago(2), app("streaming-jobs", g="com.acme.data",
                                                     props={"spark.version": "3.5.1"},
                                                     deps=(f"{SPARK}-sql_2.12:${{spark.version}}:provided",
                                                           f"{SPARK}-streaming_2.12:${{spark.version}}:provided",
                                                           "io.delta:delta-spark_2.12:3.1.0"))),
    })
    add("data", "data/feature-store", {
        "main": ("f5s0001", ago(16), app("feature-store", g="com.acme.data",
                                         dm=(f"{SPARK}-core_2.12:3.4.0",),
                                         deps=("com.acme.data:etl-core:0.9.3",))),
    })
    add("data", "data/broken-pom", {
        "main": ("b0k0001", ago(27), {"pom.xml": "<project><artifactId>oops</artifactId>"}),
    })
    add("data", "data/notebooks", {"main": ("n8b0001", ago(10), {"requirements.txt": "pandas"})})

    if not first_run:
        ids = {g["path_with_namespace"]: g["id"] for grp in gl.groups.values() for g in grp}
        # fetch of a new commit fails: the facts of the first run's commit are kept
        gl.broken.add(ids["web/media-service"])
        # the new branch of a new repo cannot be read: Spark not known yet
        gl.broken_shas.add("a9x0002")
        # branch listing fails: the first run's branches and facts are kept
        gl.broken_branches.add(ids["data/warehouse-sync"])


def run(first_run: bool) -> None:
    gl = SampleGitLab()
    seed(gl, first_run)
    cli.GitLabClient = lambda url, token, pool_size=8: gl
    cli.datetime = FixedDatetime
    os.environ["GITLAB_TOKEN"] = "fake"
    rc = cli.main(["--suffix=-framework", "--groups", GROUPS, "--url", gl.url, "--output", str(OUT)])
    if rc != 0:
        raise SystemExit(rc)


def decide(decisions: dict[str, dict]) -> None:
    """What the web UI does when repos are put in or taken out and the file downloaded."""
    data = json.loads(OUT.read_text(encoding="utf-8"))
    for path, migration in decisions.items():
        data["repos"][path]["migration"] = {**migration, "updated_at": ago(1)}
    OUT.write_text(json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    OUT.unlink(missing_ok=True)
    run(first_run=True)
    decide({
        "data/legacy-batch": {"in_scope": False, "reason": "decommissioned in Q1 2027"},
        "payments/old-gateway": {"in_scope": False, "reason": "replaced by payment-api"},
        "data/ingest": {"in_scope": True},
        "payments/ledger": {"in_scope": True},
    })
    run(first_run=False)
