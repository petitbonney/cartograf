# cartograf web UI

A static page for exploring cartograf's output file. Built with Vite, Svelte 5 and TypeScript; no runtime dependencies.

- **Overview**: the Spark migration scope (Spark repos, in the migration, not decided yet, left out, Spark versions, how Spark comes in), then counts, repositories by kind, framework health, review summary, last-run stats.
- **Frameworks**: latest version and the versions in use, with how many repositories are on each, and the Spark version of each framework release.
- **Repositories**: every repository in the file by default. Filter by Spark use, migration scope (in, out, not decided yet), Spark version, path, group, kind, framework and version health. A checkbox per repository puts it in or out of the migration; the header checkbox does it for every repository shown. Each repository has a detail page with its Spark usage per branch (where it comes from, declared → resolved), the migration toggle with an optional reason, every framework link, and links to GitLab.
- **Scope**: the undecided repositories, one card at a time: frameworks first (the most used first), then repositories, then repositories with review items. Swipe the card (or drag it with the mouse) right to put it in the migration, left to leave it out. Keys: **→** in, **←** out, **↓** skip, **↑** open in GitLab. Leaving a framework out also leaves out the undecided repositories under it (skipped ones included), so they don't come up. A skipped repository stays undecided and does not come back: it is saved in the file as skipped (an undoable change, downloaded with the others). Once every other repository is decided, **Go over the skipped repositories** shows the skipped ones only, in the same order; skipping one again leaves it skipped for the next person. So a first person can go over everything and skip what they cannot decide, download the file and hand it on, and the next person opens it and goes over only what was skipped. The card shows the Spark version and how it comes in, the frameworks used, the branches and any review items. **Merge decisions from a file…** brings in the decisions of an older copy of the file (see below).
- **Review**: the review queue grouped by type, most useful first.

Filters live in the URL (`#/repos?fw=platform/acme-framework&health=behind`), so a view can be shared as a link.

## Migration scope and download

Every Spark repository, and every repository not read yet, is out of the migration until it is put in, on the Scope page or with its checkbox. Changes stay in the page until you click **Download JSON**. That writes the whole file with the changes as `cartography-YYYY-MM-DDTHH-MM.json` (local time), then carries on from it. The header counts unsaved changes, and the page asks before closing, or before opening another file, while some are unsaved.

Unsaved changes are also kept in the browser (`localStorage`) as you make them, so closing or reloading the page by accident does not lose them. They belong to the file they were made on: opening that same file again (or reloading a page that opens it on its own) brings them back, as one change that **Ctrl+Z** drops. The page without a file lists the changes kept and which file to open, with a **Forget** button for each. They are deleted once downloaded, undone, or discarded when opening another file; the five most recent files are kept.

**Ctrl+Z** (**Cmd+Z** on macOS) undoes the last scope change, a header checkbox, a swipe, or a framework with the repos under it counting as one change; **Ctrl+Shift+Z** or **Ctrl+Y** redoes it. A notice at the bottom says what was undone. In a text field these keys keep their usual meaning. The history starts again when you open a file or download.

Only decisions are stored, as `repos.<path>.migration: {in_scope: true|false, reason, framework, skipped, updated_at}`; a repository without one, or skipped (`in_scope: false, skipped: true`), is undecided. The download uses the CLI's exact formatting, so it diffs cleanly. Pass it to the next run with `--output`: the crawl keeps the flags, renamed repos included (a repo no longer visible is dropped with its flag).

### Merging decisions from another file

A crawl run on a file without your latest decisions (e.g. the original `cartography.json` rather than the file you downloaded) gives a file where those repositories are undecided again. To get them back, open the new file, then use **Merge decisions from a file…** on the Scope page and pick the older one. The open file stays the base: its repositories and facts are kept, and only the other file's decisions come in, as one change (**Ctrl+Z** undoes it), unsaved until you download. Repositories are matched by project ID, then by path, so renamed ones keep their decision.

For each repository, the stronger decision wins: in or out > skipped > none. When one file has it in and the other out, the more recent decision (`updated_at`) is kept, and the open file's on a tie. Out with a framework is not copied: once the decisions are merged, every framework that is out leaves out the undecided repositories under it again, new ones included, and repositories whose framework is no longer out are undecided again.

A panel then lists what changed: the decisions taken from the other file, the repositories left out with their framework or undecided again, the decisions on repositories the open file no longer has (dropped), and the repositories decided differently in the two files, each with a button to use the other file's decision instead. It warns when the other file comes from a later crawl, since only its decisions are used.

**Scope list (JSON)**, in the Overview's migration scope card, downloads the repositories in the migration (frameworks included) as `migration-scope-YYYY-MM-DDTHH-MM.json`, sorted by path. Each entry has the repository's `path`, its `kind` (`framework`, `linked`: uses a framework, or `adhoc`: Maven, no framework), the `frameworks` it uses (for a framework, the frameworks it builds on; empty for an ad hoc repository), its `project_id`, the `branches` the crawl read (the default branch first, then the others by name) and its GitLab `web_url`:

```json
[
  {
    "path": "grp/svc",
    "kind": "linked",
    "frameworks": ["grp/acme-framework"],
    "project_id": 456,
    "branches": ["main", "develop", "release/2.0"],
    "web_url": "https://gitlab.example.com/grp/svc"
  }
]
```

It follows the page, unsaved changes included. Undecided, skipped and left-out repositories are not listed. It does not touch the data file or its unsaved changes.

Version health compares each framework link with the framework's latest version: up to date, behind, unresolved (no version found), or not comparable (ranges, or versions that can't be ordered).

## Data

The page loads data in this order:

1. `?data=<path>` in the page URL, e.g. `?data=cartography.json`. Only a relative path on the same site is accepted.
2. Otherwise the file named in [public/config.json](public/config.json), which ships with every build. It defaults to `{"data": null}`: nothing is published, and the page makes no request for data that could fail. To publish a file, put it next to `index.html` and set `{"data": "cartography.json"}`.
3. A file chosen with **Open file…** or dropped anywhere on the page. It is read in the browser and not uploaded.
4. **Try the sample data** loads [public/sample.json](public/sample.json): fictional repositories, produced by running the real crawl and analysis against a fake GitLab.

To regenerate the sample after a change to the analysis, run this from the repository root (bash). Behind a proxy or a PyPI mirror, add the same certificate and index options that [run-in-docker.sh](../run-in-docker.sh) uses:

```bash
docker run --rm -v "$PWD":/w -w /w python:3.13-slim sh -c 'pip install -q -r requirements.txt -r requirements-dev.txt && python web/scripts/make_sample.py'
```

## Develop

Node 22 or later (bash or fish):

```bash
cd web
```

```bash
npm ci
```

```bash
npm run dev
```

To test with a real file, copy it to `web/public/cartography.json` and open `http://localhost:5173/?data=cartography.json`. That path is git-ignored so it can't be committed by accident.

Checks, as in CI:

```bash
npm run check
```

```bash
npm test
```

```bash
npm run build
```

`npm run build` writes `web/dist/`. Asset paths are relative (`base: './'`) and routing uses the URL hash, so the build works from any subpath with no server configuration.

## Publish

**GitHub Pages**: [.github/workflows/pages.yml](../.github/workflows/pages.yml) builds and deploys on every push to `main` that touches `web/`. Turn it on once under *Settings → Pages → Source: GitHub Actions*. GitHub Pages sites are public, so this publishes only the UI and the sample. People open their own file in the page.

**GitLab Pages**: [.gitlab-ci.yml](../.gitlab-ci.yml) does the same on the default branch, and type-checks and tests merge requests. To publish your data with the site, commit `cartography.json` at the repository root and set the CI/CD variable `CARTOGRAF_PUBLISH_DATA=true`: the job copies it next to `index.html` and points `config.json` at it. Only do this with Pages access control on. Behind a TLS-intercepting proxy, set `NODE_EXTRA_CA_CERTS` as a CI/CD *file* variable with your CA certificate so `npm ci` can reach the registry.
