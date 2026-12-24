/**
 * Fiche technique d'une issue — timeline workflow.
 *
 * Fetch history events + issue detail (file source) et rend chronologie
 * complète : création → recherche(s) → grab → download (client) →
 * import → complet. Chaque étape affiche timestamp, type, liens
 * (torrent/pack), status, données spécifiques.
 *
 * Utilisé dans le tab "Fiche technique" du modal Edit Issue.
 */
import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Trans, useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import {
  Calendar,
  Search,
  Download,
  Package,
  Import as ImportIcon,
  Sparkles,
  ShieldAlert,
  AlertCircle,
  Loader2,
  ExternalLink,
  FileText,
  Clock,
  ChevronDown,
  ChevronRight,
} from 'lucide-react'

import { getHistory, type HistoryEntry } from '@/api/history'
import { getIssue, type Issue } from '@/api/issues'
import { Badge } from '@/components/ui/badge'
import { AIEnrichmentDetail } from '@/components/HistoryDetailModal'

interface Props {
  issueId: number | null
}

// ─── Timeline event mapper ────────────────────────────────────────────

interface TimelineStep {
  at: string
  icon: typeof Calendar
  iconColor: string
  title: string
  subtitle?: string
  details?: React.ReactNode
  /** Payload data d'un event ai_enrichment — rendu par AIEnrichmentDetail
   *  (zones + crops + tabs Python/Vision) via un collapsible. */
  aiData?: Record<string, unknown>
  raw?: HistoryEntry
}

function formatDate(iso: string | null, locale: string): string {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString(locale, {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

function formatBytes(bytes: number | null | undefined): string {
  if (!bytes) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`
}

function eventToStep(e: HistoryEntry, t: TFunction): TimelineStep {
  const d = (e.data ?? {}) as Record<string, unknown>
  const at = e.date
  switch (e.eventType) {
    case 'searched': {
      const w = d.winner as { title?: string; confidence?: number } | null | undefined
      const totals = d.totals as { raw?: number; after_date_match?: number } | undefined
      const ag = d.auto_grab as {
        threshold?: number
        eligible?: boolean
        attempted?: boolean
        success?: boolean | null
        message?: string | null
      } | undefined

      // Explique clairement pourquoi le grab a eu lieu / n'a pas eu lieu.
      // 4 cas : envoyé OK / envoyé KO / bloqué par gate custom / bloqué
      // par threshold. Le user doit toujours savoir POURQUOI.
      let grabLine: { color: string; text: string } | null = null
      if (ag) {
        if (ag.attempted && ag.success) {
          grabLine = { color: 'text-emerald-400', text: t('techDetail.grabSent') }
        } else if (ag.attempted && !ag.success) {
          grabLine = { color: 'text-red-400', text: t('techDetail.grabFailed', { message: ag.message ?? '?' }) }
        } else if (ag.message) {
          // Bloqué par un hard-gate (title/word/python_score/disabled).
          grabLine = { color: 'text-amber-400', text: t('techDetail.grabBlocked', { message: ag.message }) }
        } else if (w && ag.threshold != null && w.confidence != null) {
          // Bloqué par le seuil composite — pas de message, on infère.
          if (w.confidence >= ag.threshold) {
            grabLine = {
              color: 'text-amber-400',
              text: t('techDetail.grabNotTried'),
            }
          } else {
            grabLine = {
              color: 'text-amber-400',
              text: t('techDetail.grabBelowThreshold', {
                score: w.confidence.toFixed(1),
                threshold: ag.threshold.toFixed(0),
              }),
            }
          }
        }
      }

      return {
        at, icon: Search, iconColor: 'text-blue-400',
        title: t('techDetail.wantedSearch'),
        subtitle: (d.query as string) ?? undefined,
        details: (
          <div className="space-y-1 text-xs">
            <div className="text-zinc-400">
              {t('techDetail.candidates', {
                raw: totals?.raw ?? '?',
                kept: totals?.after_date_match ?? '?',
              })}
            </div>
            {w ? (
              <div className="rounded border border-purple-500/30 bg-purple-500/5 p-2">
                <div className="text-purple-300 font-medium">
                  {t('techDetail.winner')} ({w.confidence?.toFixed(1)}%)
                  {ag?.threshold != null && (
                    <span className="ml-2 text-zinc-500 font-normal">
                      {t('techDetail.threshold', { value: ag.threshold.toFixed(0) })}
                    </span>
                  )}
                </div>
                <div className="text-zinc-200 break-all">{w.title}</div>
              </div>
            ) : (
              <div className="text-zinc-500 italic">{t('techDetail.noWinner')}</div>
            )}
            {grabLine && (
              <div className={grabLine.color}>{grabLine.text}</div>
            )}
          </div>
        ),
        raw: e,
      }
    }
    case 'ai_ranker': {
      const conf = d.confidence as number | null | undefined
      const pick = d.ai_picked_index as number | null | undefined
      const mode = d.applied_mode as string | undefined
      return {
        at, icon: Sparkles, iconColor: 'text-purple-400',
        title: t('techDetail.aiRanker'),
        subtitle: `${mode ?? '?'} · pick=${pick ?? t('techDetail.refused')} · conf=${conf ? (conf * 100).toFixed(0) + '%' : '?'}`,
        details: d.reason ? (
          <div className="text-xs text-zinc-400 italic">{String(d.reason)}</div>
        ) : undefined,
        raw: e,
      }
    }
    case 'grab': {
      const title = d.release_title as string | undefined
      const proto = d.protocol as string | undefined
      const client = d.download_client as string | undefined
      const url = d.download_url as string | undefined
      return {
        at, icon: Download, iconColor: 'text-amber-400',
        title: t('techDetail.grab'),
        subtitle: `${proto ?? '?'} → ${client ?? '?'}`,
        details: (
          <div className="space-y-1 text-xs">
            {title && <div className="text-zinc-200 break-all">{title}</div>}
            {url && (
              <a href={url} target="_blank" rel="noreferrer"
                 className="inline-flex items-center gap-1 text-blue-400 hover:text-blue-300 break-all">
                <ExternalLink className="size-3 shrink-0" />
                <span className="truncate max-w-xs">{url}</span>
              </a>
            )}
            {d.match_score != null && (
              <div className="text-zinc-400">{t('techDetail.score', { value: String(d.match_score) })}</div>
            )}
          </div>
        ),
        raw: e,
      }
    }
    case 'download_completed': {
      return {
        at, icon: Download, iconColor: 'text-emerald-400',
        title: t('techDetail.downloadDone'),
        subtitle: (d.download_id as string) ?? undefined,
        raw: e,
      }
    }
    case 'import': {
      const path = d.imported_to as string | undefined
      return {
        at, icon: ImportIcon, iconColor: 'text-emerald-400',
        title: t('techDetail.importDone'),
        subtitle: e.details ?? undefined,
        details: path ? (
          <div className="text-xs text-zinc-400 break-all font-mono">{path}</div>
        ) : undefined,
        raw: e,
      }
    }
    case 'ai_enrichment': {
      const status = d.status as string | undefined
      const steps = (d.steps as unknown[] | undefined)?.length ?? 0
      const elapsed = d.total_elapsed_ms as number | undefined
      return {
        at, icon: Sparkles, iconColor: 'text-purple-400',
        title: t('techDetail.aiEnrichment'),
        subtitle: `${status ?? '?'} · ${t('techDetail.stepCount', { count: steps })} · ${elapsed ? (elapsed / 1000).toFixed(1) + 's' : '?'}`,
        aiData: d,
        raw: e,
      }
    }
    case 'error': {
      return {
        at, icon: AlertCircle, iconColor: 'text-red-400',
        title: t('techDetail.error'),
        subtitle: e.details ?? undefined,
        raw: e,
      }
    }
    default:
      return {
        at, icon: Clock, iconColor: 'text-zinc-500',
        title: e.eventType,
        subtitle: e.details ?? undefined,
        raw: e,
      }
  }
}

// ─── Component ────────────────────────────────────────────────────────

export function IssueTechnicalDetail({ issueId }: Props) {
  const { t, i18n } = useTranslation()
  const issueQ = useQuery({
    queryKey: ['issue', issueId],
    queryFn: () => getIssue(issueId!),
    enabled: issueId != null,
  })

  const histQ = useQuery({
    queryKey: ['history', 'issue', issueId],
    queryFn: () => getHistory({ issueId: issueId!, pageSize: 100 }),
    enabled: issueId != null,
  })

  const timeline = useMemo(() => {
    const events = histQ.data?.records ?? []
    const steps = events.map((e) => eventToStep(e, t))
    // Ordre chronologique croissant (plus vieux en haut)
    steps.sort((a, b) => new Date(a.at).getTime() - new Date(b.at).getTime())
    return steps
  }, [histQ.data, t])

  if (issueId == null) return null

  const issue = issueQ.data as Issue | undefined
  const file = issue?.file

  return (
    <div className="space-y-4 max-h-[65vh] overflow-y-auto pr-1">
      {/* Résumé issue */}
      <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3 space-y-1.5">
        <div className="flex items-center gap-2">
          <FileText className="size-4 text-zinc-400" />
          <span className="text-sm text-zinc-200 font-medium">{t('techDetail.issue')}</span>
          {issue?.status && (
            <Badge variant="outline" className="text-xs">{issue.status}</Badge>
          )}
        </div>
        <div className="grid grid-cols-2 gap-2 text-xs">
          <KV label={t('techDetail.number')} value={issue?.number != null ? `#${issue.number}` : '—'} />
          <KV label={t('techDetail.date')} value={issue?.publicationDate ?? '—'} />
          <KV label={t('techDetail.created')} value={formatDate(issue?.addedAt ?? null, i18n.language)} />
          <KV label={t('techDetail.lastScan')} value={formatDate(issue?.lastSearchedAt ?? null, i18n.language)} />
        </div>
      </div>

      {/* Fichier source si présent */}
      {file && (
        <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3 space-y-1.5">
          <div className="flex items-center gap-2">
            {file.sourceType === 'pack' ? (
              <Package className="size-4 text-purple-400" />
            ) : (
              <Download className="size-4 text-amber-400" />
            )}
            <span className="text-sm text-zinc-200 font-medium">
              {t('techDetail.sourceFile')}
            </span>
            <Badge variant="outline" className="text-xs">
              {file.sourceType ?? 'torrent'}
            </Badge>
          </div>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <KV label={t('techDetail.importedOn')} value={formatDate(file.importedAt, i18n.language)} />
            <KV label={t('techDetail.size')} value={formatBytes(file.size)} />
            <KV label={t('techDetail.quality')} value={file.quality} />
            <KV label={t('techDetail.format')} value={file.format} />
          </div>
          {file.originalFilename && (
            <div className="text-xs">
              <span className="text-zinc-500">{t('techDetail.labelColon', { label: t('techDetail.originalName') })} </span>
              <span className="text-zinc-300 font-mono break-all">
                {file.originalFilename}
              </span>
            </div>
          )}
          {file.sourceType === 'pack' && file.sourcePackName && (
            <div className="text-xs">
              <span className="text-zinc-500">{t('techDetail.labelColon', { label: t('techDetail.pack') })} </span>
              <span className="text-purple-300">{file.sourcePackName}</span>
            </div>
          )}
          {file.sourceReleaseTitle && (
            <div className="text-xs">
              <span className="text-zinc-500">{t('techDetail.labelColon', { label: t('techDetail.release') })} </span>
              <span className="text-zinc-300 break-all">
                {file.sourceReleaseTitle}
              </span>
            </div>
          )}
          {file.relativePath && (
            <div className="text-xs">
              <span className="text-zinc-500">{t('techDetail.labelColon', { label: t('techDetail.path') })} </span>
              <span className="text-zinc-400 font-mono break-all">
                {file.relativePath}
              </span>
            </div>
          )}
        </div>
      )}

      {/* Timeline workflow */}
      <div>
        <div className="text-xs uppercase tracking-wide text-zinc-500 mb-2">
          {t('techDetail.timeline')} ({timeline.length})
        </div>
        {histQ.isLoading ? (
          <div className="flex items-center gap-2 text-zinc-500 text-sm py-6 justify-center">
            <Loader2 className="size-4 animate-spin" />
            {t('techDetail.loadingHistory')}
          </div>
        ) : timeline.length === 0 ? (
          <div className="rounded border border-dashed border-zinc-800 py-6 text-center text-xs text-zinc-500">
            {t('techDetail.noEvents')}
          </div>
        ) : (
          <div className="relative pl-6 space-y-3">
            <div className="absolute left-2 top-2 bottom-2 w-px bg-zinc-800" />
            {timeline.map((s, i) => (
              <TimelineStepRow key={i} step={s} />
            ))}
          </div>
        )}
      </div>

      {/* Avertissement si status wanted sans event */}
      {issue?.status === 'wanted' && timeline.length === 0 && (
        <div className="rounded border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-amber-200 flex items-start gap-2">
          <ShieldAlert className="size-4 shrink-0 mt-0.5" />
          <div>
            <Trans i18nKey="techDetail.wantedNoSearch" components={{ strong: <strong /> }} />
          </div>
        </div>
      )}
    </div>
  )
}

function KV({ label, value }: { label: string; value: string | number | null | undefined }) {
  const { t } = useTranslation()
  return (
    <div className="flex items-baseline gap-2">
      <span className="text-zinc-500 shrink-0">{t('techDetail.labelColon', { label })}</span>
      <span className="text-zinc-200 truncate">
        {value == null || value === '' ? '—' : String(value)}
      </span>
    </div>
  )
}

/** Une ligne de timeline — pour un event ai_enrichment, expose un
 *  chevron qui déplie le rendu complet (zones + crops + tabs Python/
 *  Vision) via `AIEnrichmentDetail`. Pour les autres types, rendu
 *  compact classique. */
function TimelineStepRow({ step: s }: { step: TimelineStep }) {
  const { t, i18n } = useTranslation()
  const [open, setOpen] = useState(false)
  const Icon = s.icon
  const hasAI = !!s.aiData

  return (
    <div className="relative">
      <div className="absolute -left-6 top-0.5 w-4 h-4 rounded-full bg-zinc-950 border border-zinc-700 flex items-center justify-center">
        <Icon className={`size-2.5 ${s.iconColor}`} />
      </div>
      <div className="text-[10px] text-zinc-500 tabular-nums">
        {formatDate(s.at, i18n.language)}
      </div>
      <div className="flex items-center gap-1.5">
        {hasAI && (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            className="text-zinc-500 hover:text-zinc-300 -ml-0.5"
            title={open ? t('techDetail.closeDetail') : t('techDetail.showOcr')}
          >
            {open ? (
              <ChevronDown className="size-3.5" />
            ) : (
              <ChevronRight className="size-3.5" />
            )}
          </button>
        )}
        <div className="text-sm text-zinc-200 font-medium">{s.title}</div>
      </div>
      {s.subtitle && (
        <div className="text-xs text-zinc-400 break-all">{s.subtitle}</div>
      )}
      {s.details && <div className="mt-1">{s.details}</div>}
      {hasAI && open && (
        <div className="mt-2 rounded border border-purple-950/40 bg-purple-950/10 p-3">
          <AIEnrichmentDetail data={s.aiData!} />
        </div>
      )}
    </div>
  )
}
