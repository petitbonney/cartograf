#!/usr/bin/env python3
"""
Find the GitLab root groups of every project matching any of the given strings,
and show which strings led to each root group.

Projects are matched on name / path / description (GitLab "projects" search scope).
Projects living in a user's personal namespace are ignored.

Usage:
    export GITLAB_URL=https://gitlab.example.com
    export GITLAB_TOKEN=glpat-xxxxxxxx          # needs read_api scope
    ./gitlab_root_groups.py "foo bar" baz "qux  foo"
    echo "foo bar baz" | ./gitlab_root_groups.py

Output (sorted by root group, one per line; each string is followed by the
number of projects in that root group it matched):
    group-a: bar (3), foo (1)
    group-b: baz (2)
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

PER_PAGE = 100


def api_get(base_url, token, path, params=None):
    """GET a GitLab API endpoint, returning (json_body, headers)."""
    url = f"{base_url.rstrip('/')}/api/v4{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"PRIVATE-TOKEN": token})
    try:
        with urllib.request.urlopen(req) as resp:
            return json.load(resp), resp.headers
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise SystemExit(f"GitLab API error {e.code} on {url}\n{body}") from None


def api_get_all(base_url, token, path, params):
    """Iterate over every item of a paginated GitLab endpoint."""
    page = 1
    while page:
        items, headers = api_get(
            base_url, token, path, {**params, "per_page": PER_PAGE, "page": page}
        )
        yield from items
        next_page = headers.get("X-Next-Page")
        page = int(next_page) if next_page else None


def flatten_terms(strings):
    """Flat-map: split each string on whitespace, then de-duplicate (order kept)."""
    return list(dict.fromkeys(word for s in strings for word in s.split()))


def root_groups_for_term(base_url, token, term):
    """Return {root group: number of matching projects} for projects matching term.

    Projects in user namespaces are ignored.
    """
    projects_by_group = {}
    for project in api_get_all(base_url, token, "/search",
                               {"scope": "projects", "search": term}):
        namespace = project["namespace"]
        if namespace["kind"] == "user":
            continue
        group = namespace["full_path"].split("/", 1)[0]
        projects_by_group.setdefault(group, set()).add(project["id"])
    return {group: len(ids) for group, ids in projects_by_group.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("strings", nargs="*",
                        help="strings to search for (read from stdin if omitted)")
    parser.add_argument("--url", default=os.environ.get("GITLAB_URL"),
                        help="GitLab base URL (default: $GITLAB_URL)")
    parser.add_argument("--token", default=os.environ.get("GITLAB_TOKEN"),
                        help="GitLab token (default: $GITLAB_TOKEN)")
    args = parser.parse_args()

    if not args.url or not args.token:
        parser.error("GitLab URL and token are required (--url/--token or env vars)")

    strings = args.strings or sys.stdin.read().splitlines()
    terms = flatten_terms(strings)

    # root group -> {term: number of matching projects} (terms kept in input order)
    found_by = {}
    for term in terms:
        groups = root_groups_for_term(args.url, args.token, term)
        print(f"[{term}] -> {len(groups)} root group(s)", file=sys.stderr)
        for group, count in groups.items():
            found_by.setdefault(group, {})[term] = count

    for group in sorted(found_by, key=str.lower):
        details = ", ".join(f"{term} ({count})" for term, count in found_by[group].items())
        print(f"{group}: {details}")


if __name__ == "__main__":
    main()
