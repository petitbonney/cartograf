<script lang="ts">
  import KindBadge from '../components/KindBadge.svelte'
  import MergePanel from '../components/MergePanel.svelte'
  import SparkChip from '../components/SparkChip.svelte'
  import VersionChip from '../components/VersionChip.svelte'
  import { fmtDate, fmtNum, plural } from '../lib/format'
  import { migratable, nameOf, reviewTitle, SPARK_USES, SPARK_VIA, type Model } from '../lib/model'
  import { href } from '../lib/router.svelte'
  import { scopeChanges, scopeQueue, skippedRepos, STAGES, type Stage } from '../lib/scope'
  import { store } from '../lib/store.svelte'
  import type { ReviewItem } from '../lib/types'

  let { model }: { model: Model } = $props()

  // -- merging the decisions of another file --

  let mergeInput: HTMLInputElement
  function onMergePick(e: Event) {
    const input = e.currentTarget as HTMLInputElement
    const file = input.files?.[0]
    if (file) store.mergeFile(file).then(() => (last = null))
    input.value = ''
  }

  // -- the queue (follows every scope change, undo included) --

  const queue = $derived(scopeQueue(model, (p) => store.migrationOf(p), store.skippedPass))
  const current = $derived(queue[0] ?? null)
  const next = $derived(queue[1] ?? null)
  const row = $derived(current ? model.repoByPath.get(current.path)! : null)

  const total = $derived(model.repos.filter(migratable).length)
  const undecided = $derived(model.repos.filter((r) => migratable(r) && store.decisionOf(r.path) === 'undecided').length)
  const decided = $derived(total - undecided)
  const inCount = $derived(model.repos.filter((r) => migratable(r) && store.decisionOf(r.path) === 'in').length)
  const skippedCount = $derived(skippedRepos(model, (p) => store.migrationOf(p)).length)
  const inSkippedPass = $derived(store.skippedPass !== null)
  const left = $derived.by(() => {
    const n: Record<Stage, number> = { framework: 0, repo: 0 }
    for (const item of queue) n[item.stage]++
    return n
  })
  const stageOrder: Stage[] = ['framework', 'repo']

  /** Go over the skipped repos only (again, from the start). */
  function reviewSkipped() {
    store.skippedPass = []
    last = null
  }
  function endSkippedPass() {
    store.skippedPass = null
    last = null
  }

  // What taking the current framework out would also take out.
  const fwRow = $derived(current ? model.frameworkByPath.get(current.path) : undefined)
  const followers = $derived.by(() => {
    if (!current || !fwRow) return 0
    const changes = scopeChanges(model, (p) => store.migrationOf(p), [current.path], false, '')
    return Object.keys(changes).filter((p) => p !== current.path).length
  })

  // -- deciding --

  type Kind = 'in' | 'out' | 'skip'
  const THRESHOLD = 110
  let dx = $state(0)
  let dy = $state(0)
  let dragging = $state(false)
  let leaving = $state<Kind | null>(null)
  // The last action, shown until an undo (here or with Ctrl+Z) replaces the edits it made.
  let last = $state<{ text: string; undoable: boolean; edits: object } | null>(null)
  const lastShown = $derived(last && last.edits === store.edits ? last : null)
  let start = { x: 0, y: 0 }

  const reducedMotion = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

  function act(kind: Kind) {
    if (!current || leaving) return
    const path = current.path
    const name = nameOf(path)
    leaving = kind
    const finish = () => {
      if (kind === 'skip' && current.skipped) {
        // Passing over a skipped repo again: it stays skipped, and does not come back in this pass.
        store.skippedPass = [...(store.skippedPass ?? []), path]
        last = { text: `Left ${name} skipped`, undoable: false, edits: store.edits }
      } else if (kind === 'skip') {
        store.skip(path)
        last = { text: `Skipped ${name}: it stays undecided, for a pass over the skipped repositories`, undoable: true, edits: store.edits }
      } else {
        const changed = store.setInScope([path], kind === 'in')
        const more = changed.filter((p) => p !== path).length
        last = {
          text:
            kind === 'in'
              ? `Put ${name} in the migration`
              : `Left ${name} out${more ? `, with ${plural(more, 'repository', 'repositories')} under it` : ''}`,
          undoable: true,
          edits: store.edits,
        }
      }
      leaving = null
      dx = 0
      dy = 0
    }
    if (reducedMotion) finish()
    else setTimeout(finish, 200)
  }

  function openInGitLab() {
    if (row?.webUrl) window.open(row.webUrl, '_blank', 'noopener,noreferrer')
  }

  function undo() {
    store.undo()
    last = null
  }

  // -- swiping --

  function onPointerDown(e: PointerEvent) {
    if (leaving || e.button !== 0) return
    if ((e.target as HTMLElement).closest('a, button, input, select, textarea')) return
    dragging = true
    start = { x: e.clientX, y: e.clientY }
    ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  }
  function onPointerMove(e: PointerEvent) {
    if (!dragging) return
    dx = e.clientX - start.x
    dy = e.clientY - start.y
  }
  function onPointerUp() {
    if (!dragging) return
    dragging = false
    if (dx > THRESHOLD) act('in')
    else if (dx < -THRESHOLD) act('out')
    else {
      dx = 0
      dy = 0
    }
  }

  const transform = $derived.by(() => {
    if (leaving === 'in') return 'translate(130%, -4%) rotate(18deg)'
    if (leaving === 'out') return 'translate(-130%, -4%) rotate(-18deg)'
    if (leaving === 'skip') return 'translateY(45%) scale(0.92)'
    if (!dx && !dy) return 'none'
    return `translate(${dx}px, ${dy * 0.25}px) rotate(${dx / 22}deg)`
  })
  const inOpacity = $derived(leaving === 'in' ? 1 : Math.max(0, Math.min(1, dx / THRESHOLD)))
  const outOpacity = $derived(leaving === 'out' ? 1 : Math.max(0, Math.min(1, -dx / THRESHOLD)))

  // -- keyboard: ← out, → in, ↑ open in GitLab, ↓ skip --

  function isField(t: EventTarget | null): boolean {
    const el = t as HTMLElement | null
    return !!el && (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName))
  }
  function onKeyDown(e: KeyboardEvent) {
    if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || isField(e.target) || !current) return
    const actions: Record<string, () => void> = {
      ArrowLeft: () => act('out'),
      ArrowRight: () => act('in'),
      ArrowDown: () => act('skip'),
      ArrowUp: openInGitLab,
    }
    const run = actions[e.key]
    if (!run) return
    e.preventDefault()
    if (!e.repeat) run()
  }

  function detail(item: ReviewItem): string {
    const d = item.detail
    if (typeof d === 'string') return d
    if (Array.isArray(d)) return d.join(', ')
    return ''
  }
</script>

<svelte:window onkeydown={onKeyDown} />

<div class="page">
  <div class="page-head">
    <div>
      <h1>Scope</h1>
      <p>
        Swipe right to put a repository in the Spark migration, left to leave it out. Until then, it stays out.
        Skip the ones you cannot decide: they are saved as skipped, for someone else to go over.
      </p>
    </div>
    <div class="progress" aria-label="Progress">
      <div class="count">
        <strong>{fmtNum(decided)}</strong> of {fmtNum(total)} decided · <strong>{fmtNum(inCount)}</strong> in{skippedCount
          ? ` · ${fmtNum(skippedCount)} skipped`
          : ''}
      </div>
      <div class="track"><span style:width="{total ? (decided / total) * 100 : 100}%"></span></div>
      <input bind:this={mergeInput} type="file" accept=".json,application/json" hidden onchange={onMergePick} />
      <button
        class="btn ghost merge-btn"
        onclick={() => mergeInput.click()}
        title="Bring in the decisions made in an older copy of the file, e.g. after a crawl on a file without them. This file's repositories stay as they are."
      >
        Merge decisions from a file…
      </button>
    </div>
  </div>

  {#if store.mergeReport}
    <MergePanel report={store.mergeReport} />
  {/if}

  {#if inSkippedPass}
    <p class="pass">
      <span>Going over the <strong>skipped repositories</strong> only. Skipping one again leaves it skipped.</span>
      <button class="btn ghost" onclick={endSkippedPass}>Stop</button>
    </p>
  {/if}

  <ol class="stages" aria-label="Order">
    {#each stageOrder as s (s)}
      <li class:current={current?.stage === s} class:empty={!left[s]} title={STAGES[s].hint}>
        {STAGES[s].label} <span class="num">{fmtNum(left[s])}</span>
      </li>
    {/each}
    {#if !inSkippedPass && skippedCount}
      <li class="aside" title="skipped: they do not come back in this pass; go over them once every other repository is decided">
        Skipped <span class="num">{fmtNum(skippedCount)}</span>
      </li>
    {/if}
  </ol>

  {#if current && row}
    <div class="deck">
      {#if next}
        {@const n = model.repoByPath.get(next.path)}
        <div class="card behind" aria-hidden="true">
          <div class="name">{n?.name}</div>
          <div class="muted">{n?.group}</div>
        </div>
      {/if}
      {#key current.path}
        <article
          class="card current"
          class:dragging
          class:leaving={!!leaving}
          style:transform
          onpointerdown={onPointerDown}
          onpointermove={onPointerMove}
          onpointerup={onPointerUp}
          onpointercancel={onPointerUp}
          aria-live="polite"
          aria-label="{row.name}, {STAGES[current.stage].label}"
        >
          <span class="stamp in" style:opacity={inOpacity} aria-hidden="true">In</span>
          <span class="stamp out" style:opacity={outOpacity} aria-hidden="true">Out</span>

          <header>
            <div class="row">
              <span class="pill stage {current.stage}">{STAGES[current.stage].label}</span>
              {#if current.skipped}<span class="pill skipped" title={row.repo.migration?.updated_at ? `skipped on ${fmtDate(row.repo.migration.updated_at)}` : undefined}>Skipped earlier</span>{/if}
              <KindBadge kind={row.kind} />
            </div>
            <h2 class="name">{row.name}</h2>
            <div class="muted">{row.group}</div>
          </header>

          {#if fwRow}
            <p class="impact" class:none={!followers}>
              Used by {plural(fwRow.users.length, 'repository', 'repositories')}.
              {#if followers}
                Leaving it out also leaves out <strong>{plural(followers, 'undecided repository', 'undecided repositories')}</strong> under it.
              {:else}
                No undecided repository follows it.
              {/if}
            </p>
          {/if}

          <dl class="facts">
            <dt>Spark</dt>
            <dd class="row">
              {#if row.spark?.uses === 'yes'}
                <SparkChip spark={row.spark} />
                {#if row.spark.via?.length}
                  <span class="secondary">via {row.spark.via.map((v) => SPARK_VIA[v]?.label.toLowerCase() ?? v).join(', ')}</span>
                {/if}
              {:else}
                <span class="pill" title={SPARK_USES[row.sparkUses].hint}>{SPARK_USES[row.sparkUses].label}</span>
              {/if}
            </dd>
            {#if row.spark?.scala?.length}
              <dt>Scala</dt>
              <dd>{row.spark.scala.join(', ')}</dd>
            {/if}
            {#if row.cells.length}
              <dt>Frameworks</dt>
              <dd class="chips">
                {#each row.cells as c (c.framework)}<VersionChip cell={c} prefix={nameOf(c.framework)} />{/each}
              </dd>
            {/if}
            <dt>Branches</dt>
            <dd>
              {row.branchNames.join(', ') || '—'}
              {#if row.lastCommit}<span class="muted"> · last commit {fmtDate(row.lastCommit)}</span>{/if}
            </dd>
          </dl>

          {#if row.review.length}
            <div class="review">
              <h3>To review</h3>
              <ul class="plain">
                {#each row.review.slice(0, 4) as item, i (i)}
                  <li>
                    <strong>{reviewTitle(item.type)}</strong>
                    {#if detail(item)}<span class="secondary">{detail(item)}</span>{/if}
                  </li>
                {/each}
                {#if row.review.length > 4}<li class="muted">and {row.review.length - 4} more</li>{/if}
              </ul>
            </div>
          {/if}

          <footer class="row">
            <a href={href(['repos', row.path])}>Details</a>
            {#if row.webUrl}<a href={row.webUrl} target="_blank" rel="noreferrer">Open in GitLab ↗</a>{/if}
          </footer>
        </article>
      {/key}
    </div>

    <div class="actions">
      <button class="act out" onclick={() => act('out')} aria-label="Leave out of the migration (left arrow)">
        <span class="icon" aria-hidden="true">✕</span>Out<kbd>←</kbd>
      </button>
      <button class="act" onclick={() => act('skip')} aria-label="Skip: leave it undecided (down arrow)">
        Skip<kbd>↓</kbd>
      </button>
      <button class="act" onclick={openInGitLab} disabled={!row.webUrl} aria-label="Open in GitLab (up arrow)">
        GitLab<kbd>↑</kbd>
      </button>
      <button class="act in" onclick={() => act('in')} aria-label="Put in the migration (right arrow)">
        <span class="icon" aria-hidden="true">✓</span>In<kbd>→</kbd>
      </button>
    </div>
  {:else if skippedCount}
    <div class="card finished">
      {#if inSkippedPass}
        <h2>Every skipped repository is reviewed again</h2>
        <p>
          {plural(skippedCount, 'repository is', 'repositories are')} still skipped.
          {#if store.pending}Download the file to keep your {plural(store.pending, 'change')}, and pass it on.{/if}
        </p>
      {:else}
        <h2>Every repository is reviewed</h2>
        <p>
          <strong>{plural(skippedCount, 'repository', 'repositories')}</strong> skipped.
          {#if store.pending}Download the file to keep your {plural(store.pending, 'change')} and pass it on: whoever opens it can go over the skipped ones only.{/if}
        </p>
      {/if}
      <div class="row">
        {#if store.pending}<button class="btn primary" onclick={() => store.download()}>Download JSON</button>{/if}
        <button class="btn" class:primary={!store.pending} onclick={reviewSkipped}>
          {inSkippedPass ? 'Go over them again' : `Go over the ${plural(skippedCount, 'skipped repository', 'skipped repositories')}`}
        </button>
      </div>
    </div>
  {:else}
    <div class="card finished">
      <h2>Every repository is decided</h2>
      <p>
        <strong>{fmtNum(inCount)}</strong> in the migration, {fmtNum(total - inCount)} out.
        {#if store.pending}Download the file to keep your {plural(store.pending, 'change')}.{/if}
      </p>
      <div class="row">
        {#if store.pending}<button class="btn primary" onclick={() => store.download()}>Download JSON</button>{/if}
        <a class="btn" href={href(['repos'], { scope: 'in' })}>Repositories in the migration</a>
      </div>
    </div>
  {/if}

  <p class="last" role="status">
    {#if lastShown}
      {lastShown.text}
      {#if lastShown.undoable}<button class="btn ghost" onclick={undo}>Undo</button>{/if}
    {:else}
      <span class="muted">Keys: <kbd>←</kbd> out · <kbd>→</kbd> in · <kbd>↓</kbd> skip · <kbd>↑</kbd> open in GitLab · <kbd>Ctrl</kbd>+<kbd>Z</kbd> undo</span>
    {/if}
  </p>
</div>

<style>
  .page {
    max-width: 760px;
  }
  .progress {
    min-width: 220px;
    font-size: 13px;
    color: var(--ink-2);
  }
  .merge-btn {
    margin-top: 8px;
    padding-left: 0;
    padding-right: 0;
  }
  .track {
    margin-top: 6px;
    height: 6px;
    border-radius: 999px;
    background: var(--surface-2);
    overflow: hidden;
  }
  .track span {
    display: block;
    height: 100%;
    background: var(--accent);
    transition: width 0.25s ease;
  }

  .stages {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    list-style: none;
    margin: 0 0 20px;
    padding: 0;
    counter-reset: stage;
  }
  .stages li {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 3px 10px;
    border-radius: 999px;
    border: 1px solid var(--border);
    color: var(--ink-2);
    font-size: 12.5px;
  }
  .stages li.current {
    border-color: var(--accent);
    background: var(--accent-wash);
    color: var(--ink);
    font-weight: 500;
  }
  .stages li.empty {
    opacity: 0.5;
  }
  .stages li.aside {
    border-style: dashed;
  }
  .pass {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin: 0 0 12px;
    padding: 8px 12px;
    border-radius: 6px;
    background: var(--warning-wash);
    font-size: 13px;
  }
  .skipped {
    background: var(--warning-wash);
    color: var(--ink);
  }

  .deck {
    position: relative;
    max-width: 520px;
    margin: 0 auto;
    min-height: 380px;
  }
  .deck > .card {
    border-radius: 14px;
    box-shadow: var(--shadow);
  }
  .behind {
    position: absolute;
    inset: 10px 0 auto 0;
    transform: scale(0.95) translateY(14px);
    padding: 20px 22px;
    opacity: 0.6;
  }
  .behind .name {
    font-size: 20px;
    font-weight: 600;
  }
  .current {
    position: relative;
    padding: 20px 22px;
    cursor: grab;
    user-select: none;
    touch-action: pan-y;
    transition:
      transform 0.2s ease,
      opacity 0.2s ease;
  }
  .current.dragging {
    cursor: grabbing;
    transition: none;
  }
  .current.leaving {
    opacity: 0;
  }
  .stamp {
    position: absolute;
    top: 18px;
    padding: 2px 12px;
    border: 3px solid;
    border-radius: 8px;
    font-size: 22px;
    font-weight: 800;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    pointer-events: none;
  }
  .stamp.in {
    left: 18px;
    color: var(--good-ink);
    border-color: var(--good);
    transform: rotate(-12deg);
  }
  .stamp.out {
    right: 18px;
    color: var(--critical-ink);
    border-color: var(--critical);
    transform: rotate(12deg);
  }
  .current header {
    display: block;
    margin-bottom: 14px;
  }
  .current header .row {
    margin-bottom: 10px;
  }
  .current .name {
    font-size: 22px;
    overflow-wrap: anywhere;
  }
  .stage.framework {
    background: color-mix(in srgb, var(--kind-framework) 16%, transparent);
    color: var(--ink);
  }
  .impact {
    margin: 0 0 14px;
    padding: 8px 12px;
    border-radius: 6px;
    background: var(--accent-wash);
  }
  .impact.none {
    background: var(--surface-2);
    color: var(--ink-2);
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .review {
    margin-top: 14px;
    padding-top: 12px;
    border-top: 1px solid var(--grid);
  }
  .review h3 {
    margin-bottom: 6px;
  }
  .review li {
    display: flex;
    flex-direction: column;
    padding: 3px 0;
    font-size: 13px;
  }
  .review li .secondary {
    overflow-wrap: anywhere;
  }
  .current footer {
    margin-top: 16px;
    gap: 16px;
  }

  .actions {
    display: flex;
    justify-content: center;
    flex-wrap: wrap;
    gap: 10px;
    margin: 24px auto 0;
    max-width: 520px;
  }
  .act {
    font: inherit;
    font-weight: 600;
    display: inline-flex;
    align-items: center;
    gap: 8px;
    min-height: 44px;
    padding: 8px 16px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
    cursor: pointer;
  }
  .act:hover:not(:disabled) {
    background: var(--surface-2);
  }
  .act:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .act .icon {
    font-size: 16px;
  }
  .act.out {
    border-color: var(--critical);
    color: var(--critical-ink);
  }
  .act.out:hover {
    background: var(--critical-wash);
  }
  .act.in {
    border-color: var(--good);
    color: var(--good-ink);
  }
  .act.in:hover {
    background: var(--good-wash);
  }
  kbd {
    font-family: var(--mono);
    font-size: 11.5px;
    line-height: 18px;
    padding: 0 5px;
    border-radius: 4px;
    border: 1px solid var(--border);
    background: var(--surface-2);
    color: var(--ink-2);
    font-weight: 500;
  }
  .last {
    min-height: 34px;
    margin: 18px 0 0;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    font-size: 13px;
    text-align: center;
  }
  .finished {
    max-width: 520px;
    margin: 0 auto;
    padding: 28px;
    text-align: center;
  }
  .finished p {
    color: var(--ink-2);
  }
  .finished .row {
    justify-content: center;
  }

  @media (prefers-reduced-motion: reduce) {
    .current,
    .track span {
      transition: none;
    }
  }
  @media (max-width: 560px) {
    .page-head {
      flex-direction: column;
      align-items: stretch;
    }
    .current,
    .behind {
      padding: 16px;
    }
    .deck {
      min-height: 0;
    }
    .actions {
      flex-wrap: nowrap;
      gap: 6px;
    }
    .act {
      padding: 8px 12px;
    }
    .act kbd {
      display: none;
    }
  }
</style>
