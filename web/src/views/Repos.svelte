<script lang="ts">
  import KindBadge from '../components/KindBadge.svelte'
  import SparkChip from '../components/SparkChip.svelte'
  import VersionChip from '../components/VersionChip.svelte'
  import { fmtDate, fmtNum } from '../lib/format'
  import {
    compareVersions,
    filterRepos,
    HEALTH,
    HEALTH_ORDER,
    KIND_INFO,
    KIND_ORDER,
    migratable,
    nameOf,
    SPARK_USES,
    type Model,
    type RepoRow,
  } from '../lib/model'
  import { href, router } from '../lib/router.svelte'
  import { store } from '../lib/store.svelte'

  let { model }: { model: Model } = $props()

  const filter = $derived({
    q: router.param('q'),
    group: router.param('group'),
    kind: router.param('kind'),
    framework: router.param('fw'),
    health: router.param('health'),
    spark: router.param('spark'),
    scope: router.param('scope'),
    sparkVersion: router.param('sv'),
  })
  const sort = $derived(router.param('sort') || 'name')

  const sparkOrder = (r: RepoRow) => (r.sparkKey && r.spark?.version ? r.sparkKey : null)
  const sorters: Record<string, (a: RepoRow, b: RepoRow) => number> = {
    name: (a, b) => a.path.localeCompare(b.path),
    commit: (a, b) => (b.lastCommit ?? '').localeCompare(a.lastCommit ?? '') || a.path.localeCompare(b.path),
    review: (a, b) => b.review.length - a.review.length || a.path.localeCompare(b.path),
    health: (a, b) =>
      (b.health ? HEALTH[b.health].rank + 1 : 0) - (a.health ? HEALTH[a.health].rank + 1 : 0) || a.path.localeCompare(b.path),
    // oldest Spark first: those are the biggest jumps; repos without a version last
    spark: (a, b) => {
      const va = sparkOrder(a)
      const vb = sparkOrder(b)
      if (va && vb) return compareVersions(va, vb) || a.path.localeCompare(b.path)
      return (va ? 0 : 1) - (vb ? 0 : 1) || a.path.localeCompare(b.path)
    },
  }
  const rows = $derived(
    filterRepos(model.repos, filter, (p) => store.decisionOf(p)).sort(sorters[sort] ?? sorters.name),
  )
  const active = $derived(
    Object.values(filter).some(Boolean),
  )

  // The header checkbox acts on the rows shown that can be in the migration.
  const selectable = $derived(rows.filter(migratable))
  const checkedCount = $derived(selectable.filter((r) => store.inScope(r.path)).length)
  let all: HTMLInputElement | undefined = $state()
  $effect(() => {
    if (all) all.indeterminate = checkedCount > 0 && checkedCount < selectable.length
  })
  function toggleAll() {
    store.setInScope(
      selectable.map((r) => r.path),
      checkedCount < selectable.length,
    )
  }

  // Typing in the search box updates the URL without adding history entries.
  function setQ(e: Event) {
    router.setQuery({ q: (e.currentTarget as HTMLInputElement).value })
  }
</script>

{#snippet sortHeader(key: string, label: string, cls = '')}
  <th class={cls} aria-sort={sort === key ? (key === 'name' ? 'ascending' : 'descending') : undefined}>
    <button class="sort" onclick={() => router.setQuery({ sort: key === 'name' ? undefined : key })}>
      {label}{sort === key ? (key === 'name' ? ' ↑' : ' ↓') : ''}
    </button>
  </th>
{/snippet}

<div class="page">
  <div class="page-head">
    <div>
      <h1>Repositories</h1>
      <p>
        {fmtNum(rows.length)} of {fmtNum(model.repos.length)} shown
        {#if selectable.length}· <strong>{fmtNum(checkedCount)}</strong> of {fmtNum(selectable.length)} in the migration{/if}
      </p>
    </div>
  </div>

  <div class="filters">
    <input type="search" placeholder="Filter by path…" aria-label="Filter by path" value={filter.q} oninput={setQ} />
    <select aria-label="Spark" value={filter.spark} onchange={(e) => router.setQuery({ spark: e.currentTarget.value })}>
      <option value="">All repositories</option>
      <option value="yes">Spark repositories ({model.totals.spark.yes})</option>
      <option value="unknown">Spark unknown ({model.totals.spark.unknown})</option>
    </select>
    <select aria-label="Migration scope" value={filter.scope} onchange={(e) => router.setQuery({ scope: e.currentTarget.value })}>
      <option value="">In or out of the migration</option>
      <option value="in">In the migration</option>
      <option value="out">Out of the migration</option>
      <option value="todo">Not decided yet</option>
    </select>
    <select aria-label="Group" value={filter.group} onchange={(e) => router.setQuery({ group: e.currentTarget.value })}>
      <option value="">All groups</option>
      {#each model.groups as g (g)}<option value={g}>{g}</option>{/each}
    </select>
    <select aria-label="Kind" value={filter.kind} onchange={(e) => router.setQuery({ kind: e.currentTarget.value })}>
      <option value="">All kinds</option>
      {#each KIND_ORDER as k (k)}<option value={k}>{KIND_INFO[k].label} ({model.totals.byKind[k] ?? 0})</option>{/each}
    </select>
    <select aria-label="Framework" value={filter.framework} onchange={(e) => router.setQuery({ fw: e.currentTarget.value })}>
      <option value="">Any framework</option>
      {#each model.frameworks as f (f.path)}<option value={f.path}>{f.name}</option>{/each}
    </select>
    <select aria-label="Version health" value={filter.health} onchange={(e) => router.setQuery({ health: e.currentTarget.value })}>
      <option value="">Any version health</option>
      {#each HEALTH_ORDER as h (h)}<option value={h}>{HEALTH[h].label}</option>{/each}
    </select>
    {#if filter.sparkVersion}
      <a class="btn ghost" href={href(['repos'], { ...Object.fromEntries(router.query.entries()), sv: undefined })} title="Remove this filter">
        Spark <code>{filter.sparkVersion}</code> ✕
      </a>
    {/if}
    {#if active}
      <a class="btn ghost" href={href(['repos'], { sort: router.param('sort') })}>Clear filters</a>
    {/if}
  </div>

  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th class="check" title="In the migration">
            {#if selectable.length}
              <input
                bind:this={all}
                type="checkbox"
                aria-label="Put every repository shown in or out of the migration"
                checked={checkedCount === selectable.length}
                onchange={toggleAll}
              />
            {/if}
          </th>
          {@render sortHeader('name', 'Repository')}
          <th>Kind</th>
          {@render sortHeader('spark', 'Spark')}
          {@render sortHeader('health', 'Frameworks')}
          {@render sortHeader('commit', 'Last commit')}
          {@render sortHeader('review', 'Review', 'num')}
          <th class="open"><span class="sr-only">Open in GitLab</span></th>
        </tr>
      </thead>
      <tbody>
        {#each rows as r (r.path)}
          {@const canMigrate = migratable(r)}
          {@const inScope = canMigrate && store.inScope(r.path)}
          {@const migration = store.migrationOf(r.path)}
          {@const undecided = canMigrate && store.decisionOf(r.path) === 'undecided'}
          <tr class:out={canMigrate && !inScope} class:undecided>
            <td class="check">
              {#if canMigrate}
                <input
                  type="checkbox"
                  aria-label="{r.name} in the migration"
                  checked={inScope}
                  onchange={(e) => store.setInScope([r.path], e.currentTarget.checked)}
                />
              {/if}
            </td>
            <td>
              <a href={href(['repos', r.path])}><strong>{r.name}</strong></a>
              <div class="muted small">{r.group}</div>
              {#if undecided}
                <div class="small muted">Not decided yet{migration?.skipped ? ' (skipped)' : ''}</div>
              {:else if canMigrate && !inScope}
                <div class="small out-note">
                  {#if migration?.framework}
                    Out of the migration with <a href={href(['frameworks', migration.framework])}>{nameOf(migration.framework)}</a>
                  {:else}
                    Out of the migration{migration?.reason ? `: ${migration.reason}` : ''}
                  {/if}
                </div>
              {/if}
            </td>
            <td><KindBadge kind={r.kind} /></td>
            <td>
              {#if r.spark?.uses === 'yes'}
                <SparkChip spark={r.spark} />
              {:else if r.sparkUses === 'unknown'}
                <span class="pill" title={SPARK_USES.unknown.hint}>unknown</span>
              {:else}
                <span class="muted">—</span>
              {/if}
            </td>
            <td>
              <div class="chips">
                {#each r.cells.filter((c) => !filter.framework || c.framework === filter.framework) as c (c.framework)}
                  <VersionChip cell={c} prefix={nameOf(c.framework)} />
                {:else}
                  <span class="muted">—</span>
                {/each}
              </div>
            </td>
            <td class="nowrap secondary">{fmtDate(r.lastCommit)}</td>
            <td class="num">
              {#if r.review.length}<a class="pill" href={href(['repos', r.path])}>{r.review.length}</a>{:else}<span class="muted">—</span>{/if}
            </td>
            <td class="open">
              {#if r.webUrl}
                <a class="open-link" href={r.webUrl} target="_blank" rel="noreferrer" title="Open in GitLab" aria-label="Open {r.name} in GitLab">
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path d="M14 4h6v6" /><path d="M20 4l-9 9" /><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" />
                  </svg>
                </a>
              {/if}
            </td>
          </tr>
        {:else}
          <tr><td colspan="8" class="empty">No repository matches these filters.</td></tr>
        {/each}
      </tbody>
    </table>
  </div>
</div>

<style>
  .small {
    font-size: 12.5px;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .check {
    width: 28px;
    padding-right: 0;
  }
  .check input {
    width: 16px;
    height: 16px;
    margin: 0;
    vertical-align: middle;
    accent-color: var(--accent);
    cursor: pointer;
  }
  tr.out td:not(.check) {
    opacity: 0.55;
  }
  tr.undecided td:not(.check) {
    opacity: 0.8;
  }
  .out-note {
    color: var(--ink-2);
  }
  .open {
    width: 28px;
    padding-left: 0;
    text-align: right;
  }
  .open-link {
    display: inline-flex;
    padding: 4px;
    border-radius: 6px;
    color: var(--ink-2);
    vertical-align: middle;
  }
  .open-link:hover {
    color: var(--accent-ink);
    background: var(--accent-wash);
  }
  .open-link:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
</style>
