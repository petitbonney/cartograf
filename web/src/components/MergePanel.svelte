<script lang="ts">
  import { fmtDate, plural } from '../lib/format'
  import type { MergeReport } from '../lib/merge'
  import { href } from '../lib/router.svelte'
  import { decision } from '../lib/scope'
  import { store } from '../lib/store.svelte'
  import type { Migration } from '../lib/types'

  let { report }: { report: MergeReport } = $props()

  const changed = $derived(Object.keys(report.edits).length)

  const lists = $derived(
    [
      { paths: report.taken, label: 'decision taken from it', many: 'decisions taken from it', link: true },
      { paths: report.followed, label: 'repository left out with its framework', many: 'repositories left out with their framework', link: true },
      { paths: report.released, label: 'repository undecided again: its framework is no longer out', many: 'repositories undecided again: their framework is no longer out', link: true },
      { paths: report.missing, label: 'decision on a repository this file does not have', many: 'decisions on repositories this file does not have', link: false },
    ].filter((l) => l.paths.length),
  )

  function label(m: Migration): string {
    return decision(m) === 'in' ? 'In' : 'Out'
  }

  /** The side of the conflict the page shows now, if either (the repo may have been changed since). */
  function inEffect(path: string, here: Migration, there: Migration): 'here' | 'there' | null {
    const d = decision(store.migrationOf(path))
    if (d === decision(here)) return 'here'
    if (d === decision(there)) return 'there'
    return null
  }
</script>

<section class="card merge" aria-label="Merged decisions">
  <header>
    <h2>Merged the decisions of <code>{report.name}</code></h2>
    <button class="btn ghost" onclick={() => store.dismissMerge()}>Dismiss</button>
  </header>

  <p>
    {#if changed}
      {plural(changed, 'repository', 'repositories')} changed: not saved until you download the file. <kbd>Ctrl</kbd>+<kbd>Z</kbd> undoes the merge.
    {:else}
      Nothing to change: this file already has every decision of the other one.
    {/if}
  </p>

  {#if report.newer}
    <p class="notice">
      <code>{report.name}</code> comes from a later crawl than the file open. Only its decisions were used: to keep its repositories
      and facts, open it and merge the decisions of this one into it instead.
    </p>
  {/if}

  {#if lists.length}
    <ul class="plain lists">
      {#each lists as l (l.label)}
        <li>
          <details>
            <summary>{plural(l.paths.length, l.label, l.many)}</summary>
            <ul class="plain paths">
              {#each l.paths as p (p)}
                <li>{#if l.link}<a href={href(['repos', p])}>{p}</a>{:else}<code>{p}</code>{/if}</li>
              {/each}
            </ul>
          </details>
        </li>
      {/each}
    </ul>
  {/if}

  {#if report.conflicts.length}
    <h3>Decided differently in the two files</h3>
    <p class="secondary">The more recent decision is kept. Pick the other one where it is the right one.</p>
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Repository</th><th>This file</th><th>{report.name}</th><th></th></tr>
        </thead>
        <tbody>
          {#each report.conflicts as c (c.path)}
            {@const now = inEffect(c.path, c.here, c.there)}
            <tr>
              <td><a href={href(['repos', c.path])}>{c.path}</a></td>
              {#each [['here', c.here], ['there', c.there]] as const as [side, m] (side)}
                <td class:kept={now === side}>
                  <span class="pill" class:in={m.in_scope}>{label(m)}</span>
                  {#if m.reason}<span class="secondary">{m.reason}</span>{/if}
                  {#if m.updated_at}<div class="muted small">{fmtDate(m.updated_at)}</div>{/if}
                </td>
              {/each}
              <td class="nowrap">
                {#if now === 'here'}
                  <button class="btn" onclick={() => store.useDecision(c.path, c.there)}>Use {report.name}'s</button>
                {:else if now === 'there'}
                  <button class="btn" onclick={() => store.useDecision(c.path, c.here)}>Use this file's</button>
                {:else}
                  <span class="muted">changed since</span>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</section>

<style>
  .merge {
    margin-bottom: 20px;
  }
  h2 {
    font-size: 15px;
    margin: 0;
  }
  h3 {
    margin: 16px 0 2px;
  }
  p {
    margin: 0 0 8px;
    font-size: 13px;
  }
  .lists {
    font-size: 13px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .paths {
    margin: 4px 0 6px 16px;
    max-height: 180px;
    overflow-y: auto;
  }
  .table-wrap {
    margin-top: 8px;
    font-size: 13px;
  }
  td.kept {
    background: var(--accent-wash);
  }
  .pill.in {
    background: var(--good-wash);
    color: var(--good-ink);
  }
  .small {
    font-size: 12px;
  }
</style>
