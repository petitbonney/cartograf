// Shape of cartograf's output file (see README "Read the output").
// Every field the analysis may leave out is optional: the UI must not assume it.

export type LinkStatus = 'resolved' | 'managed' | 'unresolved' | 'range' | 'snapshot'
export type LinkType = 'parent' | 'bom' | 'dependency' | 'plugin' | 'inherited'
/** Older files may also hold 'non-maven', 'unknown' and 'gone' repos: the UI leaves them out. */
export type RepoKind = 'framework' | 'linked' | 'adhoc'

export interface FrameworkLink {
  framework: string
  artifact: string
  type: LinkType | string
  pom: string
  declared: string | null
  resolved: string | null
  status: LinkStatus | string
  framework_latest?: string | null
  behind?: boolean
  managed_by?: string
  via?: string
  inherited_type?: string
  reason?: string
}

export interface PomCoords {
  groupId?: string | null
  artifactId?: string | null
  version?: string | null
}

export interface PomFacts extends PomCoords {
  path: string
  error?: string
  packaging?: string
  parent?: PomCoords & { relativePath?: string | null }
  [key: string]: unknown
}

export type SparkUses = 'yes' | 'no' | 'unknown'
/** How the effective Spark version was found. */
export type SparkVersionStatus = 'resolved' | 'managed' | 'transitive' | 'unresolved' | 'conflict' | 'range' | 'snapshot'

export interface SparkUsage {
  pom: string
  artifact: string
  /** direct | parent | framework | library */
  via: string
  declared: string | null
  resolved: string | null
  status: string
  scope?: string
  through?: string
  framework?: string
  managed_by?: string
  reason?: string
}

export interface BranchSpark {
  uses: SparkUses
  via?: string[]
  version?: string | null
  version_status?: SparkVersionStatus | string
  versions?: string[]
  scala?: string[]
  scopes?: string[]
  frameworks?: string[]
  usages?: SparkUsage[]
  signals?: string[]
}

export interface RepoSpark {
  uses: SparkUses
  /** the branch `version` comes from: the default branch when it uses Spark */
  branch?: string
  version?: string | null
  version_status?: SparkVersionStatus | string
  via?: string[]
  versions?: Record<string, string[]>
  scala?: string[]
  frameworks?: string[]
  signals?: string[]
}

/** Set in the web UI; kept by the crawl. Absent (or skipped) means not decided yet, which counts as out of the migration. */
export interface Migration {
  in_scope: boolean
  reason?: string
  /** taken out with this framework, which it is under; putting the framework back in brings it back */
  framework?: string
  /** skipped on the Scope page: still not decided (with in_scope false), left for a pass over the skipped repos */
  skipped?: boolean
  updated_at?: string
}

export interface Branch {
  sha?: string
  committed_at?: string
  default?: boolean
  maven?: boolean
  kind?: string
  poms?: PomFacts[]
  framework_links?: FrameworkLink[]
  fetch_error?: string
  /** set when the fetch failed: the facts come from this older commit */
  facts_sha?: string
  spark?: BranchSpark
}

export interface Repo {
  project_id?: number
  name?: string
  web_url?: string
  default_branch?: string | null
  status?: 'active' | string
  kind?: RepoKind | string
  latest_tag?: string | null
  uses?: Record<string, Record<string, string[]>>
  branches?: Record<string, Branch>
  inventory_error?: string
  empty_repo?: boolean
  spark?: RepoSpark
  migration?: Migration
  /** framework poms read at release tags */
  tags?: Record<string, { sha?: string; version?: string; maven?: boolean; poms?: PomFacts[] }>
}

export interface Framework {
  project_id?: number
  status?: string
  branches?: Record<string, { sha?: string; version?: string | null }>
  artifacts?: string[]
  version_default_branch?: string | null
  latest_tag?: string | null
  latest?: string | null
  used_by?: string[]
  links_to?: string[]
  /** framework version -> Spark versions it brings */
  spark_versions?: Record<string, string[]>
  /** versions repos use that no crawled branch or tag has */
  versions_not_in_crawl?: string[]
}

export interface ReviewItem {
  type: string
  [key: string]: unknown
}

export interface LastRun {
  projects?: number
  branches?: number
  fetched?: number
  reused?: number
  fetch_errors?: number
  /** repos of the previous file no longer visible to the token: dropped */
  gone?: number
  tags_fetched?: number
  missing_groups?: string[]
  api_requests?: number
}

export interface Meta {
  generated_at?: string
  gitlab_url?: string
  suffix?: string
  groups?: string[]
  branch_window_days?: number
  token_user?: string
  counts?: Record<string, number>
  review_counts?: Record<string, number>
  last_run?: LastRun
  [key: string]: unknown
}

export interface Cartography {
  meta: Meta
  frameworks: Record<string, Framework>
  repos: Record<string, Repo>
  review: ReviewItem[]
}
