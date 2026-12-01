<script lang="ts">
  import HealthBadge from '../components/HealthBadge.svelte'
  import KindBadge from '../components/KindBadge.svelte'
  import ReviewItemCard from '../components/ReviewItemCard.svelte'
  import SparkChip from '../components/SparkChip.svelte'
  import VersionChip from '../components/VersionChip.svelte'
  import { fmtDate, fmtDateTime, plural, shortSha } from '../lib/format'
  import { blobUrl, linkHealth, migratable, nameOf, SPARK_STATUS, SPARK_USES, SPARK_VIA, treeUrl, type Model } from '../lib/model'
  import { href } from '../lib/router.svelte'
  import { store } from '../lib/store.svelte'
  import type { PomCoords } from '../lib/types'

  let { model, path }: { model: Model; path: string } = $props()

  const row = $derived(model.repoByPath.get(path))
  const isFramework = $derived(model.frameworkByPath.has(path))

  const coords = (c: PomCoords | undefined) =>
    c ? [c.groupId ?? '?', c.artifactId ?? '?', c.version ?? '?'].join(':') : ''
  const linkType = (l: { type: string; inherited_type?: string }) =>
    l.type === 'inherited' ? `inherited ${l.inherited_type ?? ''}` : l.type
</script>

<div class="page">
  {#if !row}
    <div class="card empty">
      <p>No repository <code>{path}</code> in this file.</p>
      <a href="#/repos">All repositories</a>
    </div>
  {:else}
    {@const repo = row.repo}
    <div class="page-head">
      <div>
        <p class="crumbs"><a href="#/repos">Repositories</a> / <a href={href(['repos'], { group: row.group })}>{row.group}</a></p>
        <h1 class="row">{row.name} <KindBadge kind={row.kind} /></h1>
      </div>
      <div class="row">
        {#if isFramework}<a class="btn" href={href(['frameworks', path])}>Framework view</a>{/if}
        {#if row.webUrl}<a class="btn" href={row.webUrl} target="_blank" rel="noreferrer">Open in GitLab ↗</a>{/if}
      </div>
    </div>

    {#if row.gone}
      <p class="notice">
        This repository is no longer visible to the token{repo.gone_since ? ` (since ${fmtDate(repo.gone_since)})` : ''}. Its last known
        facts are kept below.
      </p>
    {/if}
    {#if repo.inventory_error}
      <p class="notice critical">
        GitLab could not list this repository’s branches ({repo.inventory_error}).
        {#if row.branchNames.length}The branches below are from the previous run.{:else}Nothing is known about it yet.{/if}
      </p>
    {/if}
    {#if repo.empty_repo}<p class="notice">Empty repository: no branch.</p>{/if}

    {@const spark = row.spark}
    {@const canMigrate = migratable(row)}
    {@const migration = store.migrationOf(path)}
    {@const inScope = canMigrate && store.inScope(path)}
    {#if canMigrate || spark?.signals?.length}
    <section class="card spark" class:out={canMigrate && !inScope}>
      <header>
        <h2>Spark migration</h2>
        {#if canMigrate}
          <label class="toggle">
            <input type="checkbox" checked={inScope} onchange={(e) => store.setInScope([path], e.currentTarget.checked)} />
            In the migration
          </label>
        {/if}
      </header>
      {#if canMigrate && model.frameworkByPath.has(path)}
        <p class="muted small follow">Taking this framework out also takes out the undecided repositories that use it.</p>
      {/if}
      {#if canMigrate && store.decisionOf(path) === 'undecided'}
        <p class="small with-fw">
          Not decided yet{migration?.skipped ? ' (skipped on the Scope page)' : ''}: out of the migration until it is put in.
          <a href="#/scope">Decide on the Scope page</a>
        </p>
      {/if}
      {#if canMigrate && !inScope && migration?.framework}
        <p class="small with-fw">
          Taken out with the framework <a href={href(['frameworks', migration.framework])}>{migration.framework}</a>: putting the framework in makes it undecided again.
        </p>
      {/if}
      {#if canMigrate && !inScope}
        <label class="reason-field">
          <span class="secondary">Why it is out (optional)</span>
          <input
            type="text"
            placeholder="e.g. decommissioned, next wave, already migrated"
            value={migration?.reason ?? ''}
            onchange={(e) => store.setReason(path, e.currentTarget.value)}
          />
          {#if migration?.updated_at}<span class="muted small">since {fmtDateTime(migration.updated_at)}</span>{/if}
        </label>
      {/if}
      <dl class="facts">
        {#if canMigrate}
          <dt>Spark</dt>
          <dd title={SPARK_USES[row.sparkUses].hint}>{SPARK_USES[row.sparkUses].label}</dd>
        {/if}
        {#if spark?.uses === 'yes'}
          <dt>Version</dt>
          <dd class="row">
            <SparkChip {spark} />
            <span class="secondary">
              {SPARK_STATUS[spark.version_status ?? 'unresolved']?.hint ?? spark.version_status}{spark.branch ? ` · ${spark.branch}` : ''}
            </span>
          </dd>
          {#if Object.keys(spark.versions ?? {}).length > 1}
            <dt>Per branch</dt>
            <dd>
              {#each Object.entries(spark.versions ?? {}) as [b, vs] (b)}
                <div><span class="secondary">{b}:</span> <code>{vs.join(', ') || 'unresolved'}</code></div>
              {/each}
            </dd>
          {/if}
          <dt>Comes in</dt>
          <dd>{(spark.via ?? []).map((v) => SPARK_VIA[v]?.label ?? v).join(', ')}</dd>
          {#if spark.frameworks?.length}
            <dt>Through</dt>
            <dd>
              {#each spark.frameworks as f, i (f)}{i ? ', ' : ''}<a href={href(['frameworks', f])}>{nameOf(f)}</a>{/each}
            </dd>
          {/if}
          {#if spark.scala?.length}<dt>Scala</dt><dd><code>{spark.scala.join(', ')}</code></dd>{/if}
        {/if}
        {#if spark?.signals?.length}
          <dt>Related libraries</dt>
          <dd>{#each spark.signals as sig, i (sig)}{i ? ', ' : ''}<code>{sig}</code>{/each}</dd>
        {/if}
      </dl>
    </section>
    {/if}

    <div class="grid cols-2 top">
      <section class="card">
        <h2>Summary</h2>
        <dl class="facts">
          <dt>Path</dt><dd><code>{path}</code></dd>
          {#if repo.project_id}<dt>Project ID</dt><dd>{repo.project_id}</dd>{/if}
          <dt>Default branch</dt><dd>{row.defaultBranch ?? '—'}</dd>
          <dt>Branches analysed</dt><dd>{row.branchNames.join(', ') || '—'}</dd>
          <dt>Last commit</dt><dd>{fmtDateTime(row.lastCommit)}</dd>
          {#if repo.latest_tag}<dt>Latest tag</dt><dd><code>{repo.latest_tag}</code></dd>{/if}
          <dt>Frameworks</dt>
          <dd>
            <div class="chips">
              {#each row.cells as c (c.framework)}
                <a href={href(['frameworks', c.framework])}><VersionChip cell={c} prefix={nameOf(c.framework)} /></a>
              {:else}
                <span class="muted">none</span>
              {/each}
            </div>
          </dd>
        </dl>
      </section>

      <section class="card">
        <h2>Needs review</h2>
        {#each row.review as item, i (i)}
          <ReviewItemCard {item} showType />
        {:else}
          <p class="muted">Nothing flagged for this repository.</p>
        {/each}
      </section>
    </div>

    {#each row.branchNames as name (name)}
      {@const b = repo.branches![name]}
      {@const links = b.framework_links ?? []}
      <section class="card branch">
        <header>
          <div class="row">
            <h2>{name}</h2>
            {#if b.default}<span class="pill">default</span>{/if}
            {#if b.kind}<span class="pill">{b.kind}</span>{/if}
          </div>
          <span class="secondary">
            {#if b.sha}<a class="mono" href={treeUrl(row.webUrl, b.sha)} target="_blank" rel="noreferrer">{shortSha(b.sha)}</a> ·{/if}
            {fmtDateTime(b.committed_at)}
          </span>
        </header>

        {#if b.fetch_error}
          <p class="notice critical">
            Fetch error: {b.fetch_error}.
            {#if b.facts_sha}
              The links below come from
              <a class="mono" href={treeUrl(row.webUrl, b.facts_sha)} target="_blank" rel="noreferrer">{shortSha(b.facts_sha)}</a>,
              the last commit that was read.
            {:else}
              Nothing is known about this branch yet.
            {/if}
          </p>
        {/if}

        {#if links.length}
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Framework</th>
                  <th>Artifact</th>
                  <th>Type</th>
                  <th>Pom</th>
                  <th>Declared</th>
                  <th>Resolved</th>
                  <th>Latest</th>
                  <th>Health</th>
                </tr>
              </thead>
              <tbody>
                {#each links as l, i (i)}
                  <tr>
                    <td><a href={href(['frameworks', l.framework])}>{nameOf(l.framework)}</a></td>
                    <td><code>{l.artifact}</code></td>
                    <td class="nowrap">{linkType(l)}</td>
                    <td>
                      {#if b.sha && row.webUrl}
                        <a href={blobUrl(row.webUrl, b.sha, l.pom)} target="_blank" rel="noreferrer"><code>{l.pom}</code></a>
                      {:else}<code>{l.pom}</code>{/if}
                    </td>
                    <td><code>{l.declared ?? '—'}</code></td>
                    <td><code>{l.resolved ?? '—'}</code> <span class="muted small">{l.status}</span></td>
                    <td><code>{l.framework_latest ?? '—'}</code></td>
                    <td><HealthBadge health={linkHealth(l)} /></td>
                  </tr>
                  {#if l.via || l.managed_by || l.reason}
                    <tr class="note">
                      <td></td>
                      <td colspan="7" class="secondary small">
                        {#if l.via}via <code>{l.via}</code>{/if}
                        {#if l.managed_by}managed by <code>{l.managed_by}</code>{/if}
                        {#if l.reason}<span class="reason">{l.reason}</span>{/if}
                      </td>
                    </tr>
                  {/if}
                {/each}
              </tbody>
            </table>
          </div>
        {:else if b.maven}
          <p class="muted">No framework link on this branch.</p>
        {:else if !b.fetch_error}
          <p class="muted">No pom.xml on this branch.</p>
        {/if}

        {#if b.spark?.usages?.length}
          <h3 class="sub-h">Spark on this branch</h3>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Artifact</th>
                  <th>Pom</th>
                  <th>Comes in</th>
                  <th>Declared</th>
                  <th>Resolved</th>
                  <th>Scope</th>
                </tr>
              </thead>
              <tbody>
                {#each b.spark.usages as u, i (i)}
                  <tr>
                    <td><code>{u.artifact.replace('org.apache.spark:', '')}</code></td>
                    <td>
                      {#if b.sha && row.webUrl}
                        <a href={blobUrl(row.webUrl, b.sha, u.pom)} target="_blank" rel="noreferrer"><code>{u.pom}</code></a>
                      {:else}<code>{u.pom}</code>{/if}
                    </td>
                    <td class="nowrap" title={SPARK_VIA[u.via]?.hint}>{SPARK_VIA[u.via]?.label ?? u.via}</td>
                    <td><code>{u.declared ?? '—'}</code></td>
                    <td>
                      <code>{u.resolved ?? '—'}</code>
                      <span class="muted small">{SPARK_STATUS[u.status]?.label ?? u.status}</span>
                    </td>
                    <td class="secondary">{u.scope ?? 'compile'}</td>
                  </tr>
                  {#if u.through || u.managed_by || u.reason}
                    <tr class="note">
                      <td colspan="6" class="secondary small">
                        {#if u.through}<span class="part">through <code>{u.through}</code></span>{/if}
                        {#if u.managed_by}<span class="part">managed by <code>{u.managed_by}</code></span>{/if}
                        {#if u.reason}<span class="part reason">{u.reason}</span>{/if}
                      </td>
                    </tr>
                  {/if}
                {/each}
              </tbody>
            </table>
          </div>
        {/if}

        {#if b.poms?.length}
          <details>
            <summary>{plural(b.poms.length, 'pom')} parsed</summary>
            <ul class="plain poms">
              {#each b.poms as p (p.path)}
                <li>
                  <code>{p.path}</code>
                  {#if p.error}
                    <span class="err">{p.error}</span>
                  {:else}
                    <span class="secondary">{coords(p)}</span>
                    {#if p.packaging && p.packaging !== 'jar'}<span class="pill">{p.packaging}</span>{/if}
                    {#if p.parent}<span class="muted">parent {coords(p.parent)}</span>{/if}
                  {/if}
                </li>
              {/each}
            </ul>
          </details>
        {/if}
      </section>
    {/each}
  {/if}
</div>

<style>
  .crumbs {
    margin: 0 0 4px !important;
    font-size: 13px;
  }
  h1.row {
    gap: 12px;
  }
  .top {
    margin-bottom: 16px;
  }
  .spark {
    margin-bottom: 16px;
    border-left: 3px solid var(--accent);
  }
  .spark.out {
    border-left-color: var(--series-gray);
  }
  .spark header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .toggle {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-weight: 500;
    cursor: pointer;
  }
  .toggle input {
    width: 16px;
    height: 16px;
    margin: 0;
    accent-color: var(--accent);
  }
  .follow,
  .with-fw {
    margin: 0 0 12px;
  }
  .reason-field {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 10px;
    margin-bottom: 12px;
  }
  .reason-field input {
    font: inherit;
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 34px;
    flex: 1 1 280px;
  }
  .part + .part::before {
    content: ' · ';
    color: var(--muted);
  }
  .sub-h {
    margin: 16px 0 8px;
    font-size: 14px;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .chips a:hover {
    text-decoration: none;
  }
  .branch {
    margin-bottom: 16px;
  }
  .branch .notice {
    margin: 0 0 12px;
  }
  tr.note td {
    border-top: 0;
    padding-top: 0;
  }
  tbody tr:has(+ tr.note) td {
    border-bottom: 0;
  }
  .reason {
    color: var(--critical-ink);
  }
  .small {
    font-size: 12px;
  }
  details {
    margin-top: 12px;
  }
  .poms {
    margin-top: 8px;
    font-size: 13px;
  }
  .poms li {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    align-items: baseline;
    padding: 3px 0;
  }
  .err {
    color: var(--critical-ink);
  }
</style>
