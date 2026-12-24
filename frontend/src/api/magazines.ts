import { apiFetch } from './client'

export interface MagazinePattern {
  id: number
  magazineId: number
  pattern: string
  source: string | null
  uploader: string | null
  lastSeenAt: string
  createdAt: string
}

export interface MagazineRule {
  id: number
  magazineId: number
  ruleType: 'include' | 'exclude'
  pattern: string
}

export interface Magazine {
  id: number
  title: string
  titleSlug: string
  issn: string | null
  publisher: string | null
  country: string | null
  frequency: string
  description: string | null
  coverPath: string | null
  useLatestIssueCover: boolean
  rootFolderId: number
  qualityProfileId: number
  monitored: boolean
  monitoringStartDate: string | null
  searchTerms: string | null
  language?: string | null
  metadataProvider: string | null
  metadataProviderId: string | null
  addedAt: string
  lastSearchedAt: string | null
  lastMetadataRefresh: string | null
  excludedDays: number[] | null
  /** Weekday the magazine is expected to hit newsstands, ISO
   *  (0=Monday … 6=Sunday). Snaps weekly/biweekly forecast dates
   *  to the right day even without any real issue as seed. Null
   *  = infer from last real issue / monitoring start date. */
  releaseWeekday: number | null
  /** true = magazine auto-créé par un pack sur des metadata partielles ;
   *  invite l'utilisateur à compléter (frequency, root folder, quality). */
  isPlaceholder: boolean
  /** Toggle per-magazine du pipeline wanted_search. False = le
   *  scheduler + les auto-triggers skippent toutes les issues de ce
   *  magazine. Les recherches manuelles (bouton) restent possibles. */
  wantedSearchEnabled: boolean
  /** Tolérance en jours pour matcher un release à une issue.
   *  Défaut 0 (strict). Fallback simple si weekendDays ne colle pas. */
  dateToleranceDays: number
  /** Jours de la semaine (0=Lundi..6=Dimanche) qui se regroupent en
   *  une seule issue "édition weekend". Ex Le Monde: [5,6,0] (sam+dim+lun).
   *  Deux dates dont les weekdays tombent tous dans ce set ET dans la
   *  même semaine matchent la même issue. */
  weekendDays: number[] | null
  /** Trier les candidats envoyés au ranker IA par publish_date desc.
   *  Défaut true : les releases récents en premier — l'IA voit d'abord
   *  les candidats plausibles pour l'issue cible. */
  sortByRecentDate: boolean
  /** Override per-magazine du plancher fuzzy titre (0-100). Null =
   *  suit le défaut global wanted_search_min_title_match (80%). */
  minTitleMatchOverride: number | null
  /** Override per-magazine du seuil composite auto-grab (0-100).
   *  Null = suit le défaut global wanted_search_auto_grab_threshold. */
  autoGrabThresholdOverride: number | null
  /** Groupes multi-jours coalescés en 1 issue chacun. Remplace
   *  conceptuellement `weekendDays` (qui reste comme fallback legacy).
   *  Chaque groupe a un `type` structuré qui pilote le rendu (badge
   *  couleur) dans les rows d'issue.
   *  Ex: `[{days:[6,0], type:"regular"}, {days:[5], type:"weekend",
   *        label:"WEEK-END"}]` */
  issueGroups: {
    days: number[]
    type: 'regular' | 'weekend' | 'special'
    label: string | null
  }[] | null
  patterns: MagazinePattern[]
  rules: MagazineRule[]
  statistics: {
    issueCount: number
    availableCount: number
    missingCount: number
    percentComplete: number
    nextIssueDate: string | null
  }
}

export interface SourceInfo {
  provider: string
  providerId: string
  count: number
}

export interface MetadataSearchResult {
  provider: string
  providerId: string
  title: string
  publisher: string | null
  country: string | null
  description: string | null
  coverUrl: string | null
  issn: string | null
  frequency: string | null
  alreadyInLibrary: boolean
  sources: SourceInfo[]
  language?: string | null
  categories?: string[]
}

export const getMagazines = () =>
  apiFetch<Magazine[]>('/magazine')

export const getMagazine = (id: number) =>
  apiFetch<Magazine>(`/magazine/${id}`)

export const createMagazine = (
  data: Partial<Magazine> & { searchForMissingIssues?: boolean; coverUrl?: string },
) =>
  apiFetch<Magazine>('/magazine', {
    method: 'POST',
    body: JSON.stringify(data),
  })

export const updateMagazine = (id: number, data: Partial<Magazine>) =>
  apiFetch<Magazine>(`/magazine/${id}`, {
    method: 'PUT',
    body: JSON.stringify(data),
  })

export const deleteMagazine = (id: number, deleteFiles?: boolean) =>
  apiFetch<void>(`/magazine/${id}${deleteFiles ? '?deleteFiles=true' : ''}`, {
    method: 'DELETE',
  })

export const searchMetadata = (query: string) =>
  apiFetch<MetadataSearchResult[]>(`/magazine/lookup?query=${encodeURIComponent(query)}`)

// Asked apart from searchMetadata: the first Bookys search after a
// restart waits for FlareSolverr to get past Cloudflare.
export const searchBookysTitles = (query: string) =>
  apiFetch<MetadataSearchResult[]>(`/magazine/lookup/bookys?query=${encodeURIComponent(query)}`)

export const refreshMetadata = (id: number) =>
  apiFetch<Magazine>(`/magazine/${id}/refresh`, { method: 'POST' })

/** Déclenche wanted_search en background sur toutes les issues wanted
 *  du magazine (équivalent manuel du cycle scheduler pour ce mag). */
export const searchWantedMagazine = (id: number) =>
  apiFetch<{ magazineId: number; queued: number; message: string }>(
    `/magazine/${id}/search-wanted`,
    { method: 'POST' },
  )

/** Purge les issues wanted/upcoming/delayed sans fichier et régénère
 *  le backlog + les forecasts selon la config actuelle du magazine.
 *  Utile après un changement de weekend_days / excluded_days pour
 *  supprimer les doublons résiduels. Préserve les issues available/
 *  imported/snatched. */
export const resyncMagazineIssues = (id: number) =>
  apiFetch<{ deleted: number; backlogCreated: number; forecastsCreated: number }>(
    `/magazine/${id}/resync-issues`,
    { method: 'POST' },
  )

export interface RenamePreview {
  old_path: string
  new_path: string
}

export interface RenameResult {
  renamed: number
  results: RenamePreview[]
}

export const previewRename = (id: number) =>
  apiFetch<RenamePreview[]>(`/magazine/${id}/rename`)

export const executeRename = (id: number) =>
  apiFetch<RenameResult>(`/magazine/${id}/rename`, { method: 'POST' })

export const uploadMagazineCover = (id: number, data: FormData) =>
  apiFetch<Magazine>(`/magazine/${id}/cover`, { method: 'POST', body: data })

export const getMagazineCoverUrl = (id: number, cacheBuster?: string) =>
  `/api/v1/magazine/${id}/cover${cacheBuster ? `?v=${encodeURIComponent(cacheBuster)}` : ''}`

// Pattern management
export const addMagazinePattern = (magazineId: number, data: { pattern: string; source?: string; uploader?: string }) =>
  apiFetch<MagazinePattern>(`/magazine/${magazineId}/pattern`, {
    method: 'POST',
    body: JSON.stringify(data),
  })

export const updateMagazinePattern = (magazineId: number, patternId: number, data: { pattern?: string; source?: string; uploader?: string }) =>
  apiFetch<MagazinePattern>(`/magazine/${magazineId}/pattern/${patternId}`, {
    method: 'PUT',
    body: JSON.stringify(data),
  })

export const deleteMagazinePattern = (magazineId: number, patternId: number) =>
  apiFetch<void>(`/magazine/${magazineId}/pattern/${patternId}`, { method: 'DELETE' })

export const convertPatternToExcludeRule = (magazineId: number, patternId: number) =>
  apiFetch<MagazineRule>(`/magazine/${magazineId}/pattern/${patternId}/to-exclude-rule`, {
    method: 'POST',
  })

// Rule management
export const addMagazineRule = (magazineId: number, data: { ruleType: string; pattern: string }) =>
  apiFetch<MagazineRule>(`/magazine/${magazineId}/rule`, {
    method: 'POST',
    body: JSON.stringify(data),
  })

export const updateMagazineRule = (magazineId: number, ruleId: number, data: { ruleType?: string; pattern?: string }) =>
  apiFetch<MagazineRule>(`/magazine/${magazineId}/rule/${ruleId}`, {
    method: 'PUT',
    body: JSON.stringify(data),
  })

export const deleteMagazineRule = (magazineId: number, ruleId: number) =>
  apiFetch<void>(`/magazine/${magazineId}/rule/${ruleId}`, { method: 'DELETE' })
