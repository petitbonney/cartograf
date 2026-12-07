<script lang="ts">
  import AdoptionBars from '../components/AdoptionBars.svelte'
  import HealthBadge from '../components/HealthBadge.svelte'
  import SegmentedBar from '../components/SegmentedBar.svelte'
  import StatTile from '../components/StatTile.svelte'
  import { fmtDateTime, fmtNum, hostOf, plural } from '../lib/format'
  import {
    compareVersions,
    HEALTH,
    HEALTH_ORDER,
    KIND_INFO,
    KIND_ORDER,
    migratable,
    REVIEW_INFO,
    reviewTitle,
    safeUrl,
    SPARK_VIA,
    type Model,
  } from '../lib/model'
  import { href } from '../lib/router.svelte'
  import { store } from '../lib/store.svelte'

  let { model }: { model: Model } = $props()

  const meta = $derived(model.data.meta)
  const gitlabUrl = $derived(safeUrl(meta.gitlab_url))
  const run = $derived(meta.last_run)
  const t = $derived(model.totals)

  const kindParts = $derived(
    KIND_ORDER.map((k) => ({
      key: k,
      label: KIND_INFO[k].label,
      value: t.byKind[k] ?? 0,
      color: `var(--kind-${k})`,
      href: href(['repos'], { kind: k }),
    })),
  )
  // -- Spark migration scope (follows the scope changes made in this page)
  const sparkRows = $derived(model.repos.filter((r) => r.sparkUses === 'yes'))
  const inScope = $derived(sparkRows.filter((r) => store.inScope(r.path)))
  // Every repo in the migration, Spark not known yet included: what the scope list holds.
  const listed = $derived(model.repos.filter((r) => store.inScope(r.path)).length)
  const migratableRows = $derived(model.repos.filter(migratable))
  const outCount = $derived(migratableRows.filter((r) => store.decisionOf(r.path) === 'out').length)
  const todoCount = $derived(migratableRows.filter((r) => store.decisionOf(r.path) === 'undecided').length)
  // Until something is put in, the details describe every Spark repository.
  const shown = $derived(inScope.length ? inScope : sparkRows)
  const sparkVersions = $derived.by(() => {
    const m = new Map<string, number>()
    for (const r of shown) m.set(r.sparkKey!, (m.get(r.sparkKey!) ?? 0) + 1)
    const special = (k: string) => k === 'conflict' || k === 'unresolved'
    return [...m.entries()]
      .map(([key, n]) => ({ key, n }))
      .sort((a, b) => Number(special(a.key)) - Number(special(b.key)) || compareVersions(a.key, b.key))
  })
  const maxVersion = $derived(Math.max(1, ...sparkVersions.map((v) => v.n)))
  const viaParts = $derived(
    Object.keys(SPARK_VIA).map((v, i) => ({
      key: v,
      label: SPARK_VIA[v].label,
      value: shown.filter((r) => r.spark?.via?.includes(v)).length,
      color: `var(--series-${i + 1})`,
    })),
  )

  const healthColor = { current: 'var(--good)', behind: 'var(--warning)', unresolved: 'var(--critical)', unknown: 'var(--muted)' }
</script>

<div class="page">
  <div class="page-head">
    <div>
      <h1>Overview</h1>
      <p>
        Run of {fmtDateTime(meta.generated_at)}
        {#if gitlabUrl}on <a href={gitlabUrl} target="_blank" rel="noreferrer">{hostOf(gitlabUrl)}</a>{/if}
        {#if meta.token_user}as <strong>{meta.token_user}</strong>{/if}
        {#if meta.suffix}· frameworks end with <code>{meta.suffix}</code>{/if}
      </p>
    </div>
  </div>

  <section class="card spark">
    <header>
      <h2>Spark migration scope</h2>
      <div class="head-actions">
        <a href="#/scope">Decide on the Scope page →</a>
        <button
          class="btn"
          disabled={!listed}
          onclick={() => store.downloadScopeList()}
          title={listed
            ? `Download the ${plural(listed, 'repository', 'repositories')} in the migration as JSON: path, kind (framework, linked, ad hoc), the frameworks used and the GitLab link${store.pending ? '. Unsaved changes included' : ''}`
            : 'Nothing is in the migration yet'}
        >
          Scope list (JSON)
        </button>
      </div>
    </header>
    <div class="tiles">
      <StatTile label="Use Spark" value={t.spark.yes} sub="active repositories" href={href(['repos'], { spark: 'yes' })} />
      <StatTile label="In the migration" value={inScope.length} sub="Spark repositories" href={href(['repos'], { scope: 'in' })} />
      <StatTile label="Not decided yet" value={todoCount} sub="out until put in" href="#/scope" />
      <StatTile label="Taken out" value={outCount} sub={store.pending ? `${store.pending} unsaved change(s)` : 'decided out'} href={href(['repos'], { scope: 'out' })} />
      <StatTile label="Spark unknown" value={t.spark.unknown} sub="not read yet" href={href(['repos'], { spark: 'unknown' })} />
    </div>
    {#if shown.length}
      <div class="grid cols-2 spark-detail">
        <div>
          <h3>Spark versions {inScope.length ? 'in the migration' : 'of every Spark repository'}</h3>
          <ul class="plain bars">
            {#each sparkVersions as v (v.key)}
              <li>
                <a href={href(['repos'], inScope.length ? { scope: 'in', sv: v.key } : { sv: v.key })} class:special={v.key === 'conflict' || v.key === 'unresolved'}>
                  <code>{v.key}</code>
                </a>
                <span class="bar" style:width="{(v.n / maxVersion) * 100}%"></span>
                <span class="num secondary">{fmtNum(v.n)}</span>
              </li>
            {/each}
          </ul>
        </div>
        <div>
          <h3>How Spark comes in</h3>
          <p class="muted small">{inScope.length ? 'Repositories in the migration' : 'Spark repositories'}; one can have several.</p>
          <ul class="plain via">
            {#each viaParts as p (p.key)}
              <li title={SPARK_VIA[p.key].hint}>
                <span class="sw" style:background={p.color}></span>{p.label}
                <span class="num secondary">{fmtNum(p.value)}</span>
              </li>
            {/each}
          </ul>
        </div>
      </div>
    {/if}
  </section>

  <section class="tiles">
    <StatTile label="Repositories" value={t.active} href="#/repos" />
    <StatTile label="Frameworks" value={model.frameworks.length} href="#/frameworks" />
    <StatTile label="Using a framework" value={t.usingFrameworks} href={href(['repos'], { kind: 'linked' })} />
    <StatTile label="Behind latest" value={t.behindRepos} sub="repos on an older version" href={href(['repos'], { health: 'behind' })} />
    <StatTile label="Unresolved versions" value={t.unresolvedRepos} sub="repos" href={href(['repos'], { health: 'unresolved' })} />
    <StatTile label="To review" value={t.reviewItems} sub="items" href="#/review" />
  </section>

  <section class="card">
    <header><h2>Repositories by kind</h2><span class="muted">{plural(t.active, 'repository', 'repositories')}</span></header>
    <SegmentedBar parts={kindParts} label="Repositories by kind" />
  </section>

  <div class="grid cols-2">
    <section class="card">
      <header>
        <h2>Frameworks</h2>
        <a href="#/frameworks">All frameworks →</a>
      </header>
      {#if model.frameworks.length === 0}
        <p class="muted">No framework found. Check the suffix (<code>{meta.suffix}</code>).</p>
      {:else}
        <ul class="plain fw-list">
          {#each model.frameworks as fw (fw.path)}
            <li>
              <div class="fw-head">
                <a href={href(['frameworks', fw.path])}><strong>{fw.name}</strong></a>
                <span class="muted">{fw.group}</span>
                <span class="right">
                  {#if fw.latest}<span class="pill">latest <code>{fw.latest}</code></span>{/if}
                  <span class="secondary">{plural(fw.users.length, 'user')}</span>
                </span>
              </div>
              <SegmentedBar
                legend={false}
                label="{fw.name} users by version health"
                parts={HEALTH_ORDER.map((h) => ({ key: h, label: HEALTH[h].label, value: fw.healthCounts[h], color: healthColor[h] }))}
              />
            </li>
          {/each}
        </ul>
        <ul class="plain legend">
          {#each HEALTH_ORDER as h (h)}<li><HealthBadge health={h} /></li>{/each}
        </ul>
      {/if}
    </section>

    <section class="card">
      <header>
        <h2>Needs review</h2>
        <a href="#/review">Review queue →</a>
      </header>
      {#if model.reviewGroups.length === 0}
        <p class="muted">Nothing flagged.</p>
      {:else}
        <ul class="plain review-list">
          {#each model.reviewGroups as g (g.type)}
            <li>
              <a href={href(['review'], { type: g.type })}>
                <span class="count num">{g.items.length}</span>
                <span>
                  <strong>{reviewTitle(g.type)}</strong>
                  <span class="desc">{REVIEW_INFO[g.type]?.description ?? ''}</span>
                </span>
              </a>
            </li>
          {/each}
        </ul>
      {/if}
    </section>
  </div>

  {#if model.frameworks[0]}
    <section class="card">
      <header>
        <h2>Versions of {model.frameworks[0].name} in use</h2>
        <span class="muted">most used framework</span>
      </header>
      <AdoptionBars adoption={model.frameworks[0].adoption} latest={model.frameworks[0].latest} />
    </section>
  {/if}

  {#if run}
    <section class="card">
      <h2>Last run</h2>
      {#if run.missing_groups?.length}
        <p class="notice">
          Groups not found or not visible to the token: {#each run.missing_groups as g, i (g)}{i ? ', ' : ''}<code>{g}</code>{/each}
        </p>
      {/if}
      <dl class="facts run">
        <dt>Groups</dt>
        <dd>{#each meta.groups ?? [] as g, i (g)}{i ? ', ' : ''}<code>{g}</code>{/each}</dd>
        <dt>Projects</dt><dd>{fmtNum(run.projects)}</dd>
        <dt>Branches</dt>
        <dd>{fmtNum(run.branches)} selected · {fmtNum(run.fetched)} fetched · {fmtNum(run.reused)} unchanged</dd>
        <dt>Fetch errors</dt><dd>{fmtNum(run.fetch_errors)}</dd>
        <dt>No longer visible</dt><dd>{fmtNum(run.gone)} <span class="muted">(dropped)</span></dd>
        <dt>API requests</dt><dd>{fmtNum(run.api_requests)}</dd>
        {#if meta.extra_branches != null}<dt>Branches read</dt><dd>default + {meta.extra_branches} most recent</dd>{/if}
      </dl>
    </section>
  {/if}
</div>

<style>
  .page > section,
  .page > .grid {
    margin-bottom: 16px;
  }
  .head-actions {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
  }
  .spark .tiles {
    margin-top: 4px;
  }
  .spark-detail {
    margin-top: 16px;
  }
  h3 {
    font-size: 13.5px;
    margin: 0 0 8px;
  }
  .small {
    font-size: 12.5px;
    margin: -4px 0 8px;
  }
  .bars li {
    display: grid;
    grid-template-columns: 110px 1fr 40px;
    align-items: center;
    gap: 10px;
    padding: 3px 0;
    font-size: 13px;
  }
  .bars .bar {
    height: 8px;
    min-width: 4px;
    border-radius: 999px;
    background: var(--accent);
  }
  .bars a.special code {
    color: var(--critical-ink);
  }
  .via li {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 3px 0;
    font-size: 13px;
  }
  .via .num {
    margin-left: auto;
  }
  .sw {
    width: 10px;
    height: 10px;
    border-radius: 3px;
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 12px;
  }
  .fw-list li {
    padding: 10px 0;
    border-bottom: 1px solid var(--grid);
  }
  .fw-list li:first-child {
    padding-top: 0;
  }
  .fw-head {
    display: flex;
    align-items: baseline;
    gap: 8px;
    margin-bottom: 8px;
    flex-wrap: wrap;
  }
  .fw-head .right {
    margin-left: auto;
    display: inline-flex;
    gap: 10px;
    align-items: center;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    margin-top: 12px;
    font-size: 13px;
  }
  .review-list a {
    display: flex;
    gap: 12px;
    padding: 8px;
    margin: 0 -8px;
    border-radius: 6px;
    color: var(--ink);
  }
  .review-list a:hover {
    background: var(--hover);
    text-decoration: none;
  }
  .review-list .count {
    min-width: 32px;
    text-align: right;
    font-weight: 600;
    font-size: 15px;
  }
  .desc {
    display: block;
    color: var(--ink-2);
    font-size: 13px;
  }
  .run {
    margin-top: 8px;
  }
</style>
