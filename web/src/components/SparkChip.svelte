<script lang="ts">
  import { SPARK_STATUS, SPARK_VIA } from '../lib/model'
  import { tooltip } from '../lib/tooltip.svelte'
  import type { RepoSpark } from '../lib/types'

  let { spark }: { spark: RepoSpark } = $props()

  const status = $derived(spark.version_status ?? 'unresolved')
  const tone = $derived(
    status === 'conflict' || status === 'unresolved' ? 'bad' : status === 'range' || status === 'snapshot' ? 'warn' : 'ok',
  )
  const text = $derived(spark.version ?? SPARK_STATUS[status]?.label ?? status)
  const others = $derived(Object.entries(spark.versions ?? {}).filter(([b]) => b !== spark.branch))
  const tip = $derived(
    [
      `${spark.version ? `Spark ${spark.version}` : 'Spark version'}: ${SPARK_STATUS[status]?.hint ?? status}`,
      spark.branch ? `on ${spark.branch}` : '',
      ...others.map(([b, vs]) => `${b}: ${vs.join(', ') || 'unresolved'}`),
      spark.via?.length ? `via ${spark.via.map((v) => SPARK_VIA[v]?.label.toLowerCase() ?? v).join(', ')}` : '',
      spark.frameworks?.length ? `frameworks: ${spark.frameworks.join(', ')}` : '',
      spark.scala?.length ? `Scala ${spark.scala.join(', ')}` : '',
    ]
      .filter(Boolean)
      .join('\n'),
  )
  const differs = $derived(others.some(([, vs]) => vs.join() !== (spark.versions?.[spark.branch ?? ''] ?? []).join()))
</script>

<span class="chip {tone}" use:tooltip={tip}>
  <span class="v">{text}</span>
  {#if status === 'transitive' || status === 'managed'}<span class="how">{SPARK_STATUS[status].label}</span>{/if}
  {#if differs}<span class="diff" title="another branch uses a different Spark version">≠</span>{/if}
</span>

<style>
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 1px 8px;
    border-radius: 999px;
    font-family: var(--mono);
    font-size: 12px;
    line-height: 20px;
    white-space: nowrap;
    background: var(--accent-wash);
    color: var(--ink);
  }
  .warn {
    background: var(--warning-wash);
  }
  .bad {
    background: var(--critical-wash);
    color: var(--critical-ink);
    font-family: var(--font);
  }
  .how {
    font-family: var(--font);
    color: var(--ink-2);
    font-size: 11.5px;
  }
  .diff {
    font-family: var(--font);
    font-weight: 700;
    color: var(--ink-2);
  }
</style>
