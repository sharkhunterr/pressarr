/**
 * Compact "Activities" widget embeddable dans la page d'un
 * magazine ou d'une issue. Liste les activités asynchrones (imports,
 * analyses IA, scans, downloads) filtrées par le contexte donné,
 * avec polling léger pour rester à jour.
 */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AlertCircle, Check, Loader2 } from 'lucide-react'

import { listActivities, type Activity } from '@/api/activity'

interface Props {
  magazineId?: number
  issueId?: number
  packId?: number
  /** Nombre max d'items à afficher (défaut 5). */
  limit?: number
}

const KIND_LABEL_KEYS: Record<string, string> = {
  download: 'activitiesPanel.kind.download',
  direct_download: 'activitiesPanel.kind.directDownload',
  import: 'activitiesPanel.kind.import',
  analyze: 'activitiesPanel.kind.analyze',
  scan: 'activitiesPanel.kind.scan',
  scheduled: 'activitiesPanel.kind.scheduled',
}

export function MagazineActivitiesPanel({ magazineId, issueId, packId, limit = 5 }: Props) {
  const { t } = useTranslation()
  const q = useQuery({
    queryKey: ['activities-panel', { magazineId, issueId, packId, limit }],
    queryFn: () =>
      listActivities({
        magazineId,
        issueId,
        packId,
        limit,
        // status omis → renvoie « en cours + terminées récentes »
      }),
    refetchInterval: 5000,
    refetchIntervalInBackground: false,
  })

  const items: Activity[] = q.data ?? []

  return (
    <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3">
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs uppercase tracking-wide text-zinc-500">
          {t('activitiesPanel.title')}
        </span>
        <Link
          to="/activity"
          className="text-xs text-violet-400 hover:text-violet-300"
        >
          {t('activitiesPanel.seeAll')}
        </Link>
      </div>
      {q.isLoading ? (
        <div className="flex items-center gap-2 text-xs text-zinc-500 py-4 justify-center">
          <Loader2 className="size-3 animate-spin" />
          {t('common.loading')}
        </div>
      ) : items.length === 0 ? (
        <p className="text-xs text-zinc-500 italic py-2">
          {packId ? t('activitiesPanel.emptyPack') : t('activitiesPanel.emptyMagazine')}
        </p>
      ) : (
        <ul className="divide-y divide-zinc-800/60">
          {items.map((a) => (
            <ActivityLine key={a.id} act={a} />
          ))}
        </ul>
      )}
    </div>
  )
}

function ActivityLine({ act }: { act: Activity }) {
  const { t } = useTranslation()
  const isRunning = act.status === 'queued' || act.status === 'running'
  const isFailed = act.status === 'failed' || act.status === 'cancelled'
  const Icon = isFailed ? AlertCircle : isRunning ? Loader2 : Check
  const iconClass = isFailed
    ? 'text-red-400'
    : isRunning
      ? 'text-violet-300 animate-spin'
      : 'text-emerald-400'
  return (
    <li className="py-1.5 flex items-start gap-2">
      <Icon className={'size-3.5 mt-0.5 shrink-0 ' + iconClass} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-1.5 flex-wrap">
          <span className="text-[10px] uppercase text-zinc-500 font-mono">
            {KIND_LABEL_KEYS[act.kind] ? t(KIND_LABEL_KEYS[act.kind]) : act.kind}
          </span>
          <span className="text-xs text-zinc-100 truncate">{act.title}</span>
        </div>
        {act.statusMessage && (
          <div className="text-[11px] text-zinc-400 truncate mt-0.5">
            {act.statusMessage}
          </div>
        )}
      </div>
      {isRunning && (
        <span className="text-[10px] text-zinc-500 shrink-0 mt-0.5">
          {act.progress.toFixed(0)}%
        </span>
      )}
    </li>
  )
}
