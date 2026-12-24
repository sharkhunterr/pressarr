import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { toast } from 'sonner'
import {
  AlertCircle,
  Ban,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Download,
  FileText,
  Loader2,
  Package,
  RefreshCw,
  RotateCw,
  ShieldAlert,
  ShieldCheck,
  ShieldX,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react'

import {
  deletePackDispatchFile,
  listPackDispatchFiles,
  reanalyzePackDispatchFile,
  rescanImportedPackDispatch,
  resolvePackDispatchFile,
  unimportPackDispatchFile,
  updatePackDispatchMetadata,
  type PackDispatchFile,
  type PackDispatchMetadataOverrides,
} from '@/api/packs'
import { getMagazines, type Magazine } from '@/api/magazines'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

interface Props {
  packId: number
}

// L'UI n'expose que 3 statuts principaux (en attente / importé / ignoré).
// pending_analysis et error sont considérés comme des sous-états de "en
// attente" — les actions user restent les mêmes.
const STATUS_LABEL_KEYS: Record<PackDispatchFile['status'], string> = {
  pending_analysis: 'packDispatch.status.analyzing',
  pending_user: 'packDispatch.status.pending',
  imported: 'packDispatch.status.imported',
  ignored: 'packDispatch.status.ignored',
  error: 'packDispatch.status.pending',
}

const STATUS_STYLES: Record<PackDispatchFile['status'], string> = {
  pending_analysis: 'bg-zinc-800 text-zinc-300',
  pending_user: 'bg-amber-500/20 text-amber-200 border border-amber-500/30',
  imported: 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30',
  ignored: 'bg-zinc-700/40 text-zinc-500',
  error: 'bg-amber-500/20 text-amber-200 border border-amber-500/30',
}

type UiStatus = 'all' | 'pending' | 'imported' | 'ignored'

const STATUS_FILTERS: Array<{ value: UiStatus; labelKey: string }> = [
  { value: 'all', labelKey: 'packDispatch.filters.all' },
  { value: 'pending', labelKey: 'packDispatch.filters.pending' },
  { value: 'imported', labelKey: 'packDispatch.filters.imported' },
  { value: 'ignored', labelKey: 'packDispatch.filters.ignored' },
]

// Un fichier est "en attente d'action user" si non-imported/non-ignoré.
// pending_analysis, pending_user, error → tous listés dans "En attente".
const isPending = (s: PackDispatchFile['status']) =>
  s === 'pending_analysis' || s === 'pending_user' || s === 'error'

function formatSize(bytes: number, t: TFunction): string {
  if (!bytes) return '—'
  const u = ['b', 'kb', 'mb', 'gb']
  let i = 0
  let n = bytes
  while (n >= 1024 && i < u.length - 1) {
    n /= 1024
    i++
  }
  return `${n.toFixed(i === 0 ? 0 : 1)} ${t(`packDispatch.units.${u[i]}`)}`
}

function formatDate(iso: string, locale: string): string {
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

interface PackGrab {
  downloadId: string
  files: PackDispatchFile[]
  totalSize: number
  earliestCreatedAt: string
  counts: Record<PackDispatchFile['status'], number>
}

function groupByDownload(files: PackDispatchFile[]): PackGrab[] {
  const groups = new Map<string, PackGrab>()
  for (const f of files) {
    const key = f.downloadId || 'unknown'
    let g = groups.get(key)
    if (!g) {
      g = {
        downloadId: key,
        files: [],
        totalSize: 0,
        earliestCreatedAt: f.createdAt,
        counts: {
          pending_analysis: 0,
          pending_user: 0,
          imported: 0,
          ignored: 0,
          error: 0,
        },
      }
      groups.set(key, g)
    }
    g.files.push(f)
    g.totalSize += f.size || 0
    if (new Date(f.createdAt) < new Date(g.earliestCreatedAt)) {
      g.earliestCreatedAt = f.createdAt
    }
    g.counts[f.status]++
  }
  // Tri : grab le plus récent en haut
  return [...groups.values()].sort(
    (a, b) => new Date(b.earliestCreatedAt).getTime() - new Date(a.earliestCreatedAt).getTime(),
  )
}

export function PackDispatchTab({ packId }: Props) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [filter, setFilter] = useState<UiStatus>('all')
  const [selected, setSelected] = useState<PackDispatchFile | null>(null)
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())

  // On charge TOUT et filtre client-side pour permettre le groupement
  // par download_id sur toutes les rows (sinon les grabs mixtes seraient
  // scindés artificiellement par le filtre serveur).
  const filesQ = useQuery({
    queryKey: ['pack-dispatch', packId],
    queryFn: () => listPackDispatchFiles(packId),
    refetchInterval: (q) => {
      const data = q.state.data as PackDispatchFile[] | undefined
      if (!data) return 4000
      const live = data.some((f) => f.status === 'pending_analysis')
      return live ? 3000 : 8000
    },
    refetchIntervalInBackground: false,
  })

  const magazinesQ = useQuery({
    queryKey: ['magazines-all'],
    queryFn: () => getMagazines(),
    staleTime: 60_000,
  })

  const files = filesQ.data ?? []
  const filteredFiles = useMemo(() => {
    if (filter === 'all') return files
    if (filter === 'pending') return files.filter((f) => isPending(f.status))
    return files.filter((f) => f.status === filter)
  }, [files, filter])

  const grabs = useMemo(() => groupByDownload(filteredFiles), [filteredFiles])

  const counts = useMemo(() => {
    let pending = 0, imported = 0, ignored = 0
    for (const f of files) {
      if (isPending(f.status)) pending++
      else if (f.status === 'imported') imported++
      else if (f.status === 'ignored') ignored++
    }
    return { all: files.length, pending, imported, ignored }
  }, [files])

  const refresh = () => qc.invalidateQueries({ queryKey: ['pack-dispatch', packId] })

  const rescanMut = useMutation({
    mutationFn: () => rescanImportedPackDispatch(packId),
    onMutate: () => {
      toast.loading(
        t('packDispatch.rescanning', { count: counts.imported }),
        { id: `rescan-${packId}` },
      )
    },
    onSuccess: (res) => {
      toast.success(
        t('packDispatch.rescanDone', {
          reanalyzed: res.reanalyzed,
          total: res.total,
          count: res.errors,
        }),
        { id: `rescan-${packId}` },
      )
      qc.invalidateQueries({ queryKey: ['pack-dispatch', packId] })
    },
    onError: (e: Error) =>
      toast.error(t('packDispatch.rescanFailed', { message: e.message }), { id: `rescan-${packId}` }),
  })

  const toggleGroup = (key: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  return (
    <div className="pt-4 space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {STATUS_FILTERS.map((f) => (
          <Button
            key={f.value}
            variant={filter === f.value ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilter(f.value)}
            className={filter === f.value ? 'bg-[#7C3AED] hover:bg-[#6D28D9]' : ''}
          >
            {t(f.labelKey)}
            {counts[f.value] > 0 && (
              <span className="ml-1.5 text-xs opacity-75">{counts[f.value]}</span>
            )}
          </Button>
        ))}
        <div className="grow" />
        {counts.imported > 0 && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              if (
                confirm(t('packDispatch.rescanConfirm', { count: counts.imported }))
              )
                rescanMut.mutate()
            }}
            disabled={rescanMut.isPending}
            title={t('packDispatch.rescanTooltip')}
          >
            {rescanMut.isPending ? (
              <Loader2 className="size-3.5 animate-spin text-purple-400" />
            ) : (
              <Sparkles className="size-3.5 text-purple-400" />
            )}
            {t('packDispatch.rescanButton')}
          </Button>
        )}
        <Button variant="outline" size="sm" onClick={refresh}>
          <RefreshCw className="size-3.5" />
          {t('packDispatch.refresh')}
        </Button>
      </div>

      {filesQ.isLoading ? (
        <div className="flex items-center justify-center py-12 text-zinc-500">
          <Loader2 className="size-4 animate-spin mr-2" />
          {t('common.loading')}
        </div>
      ) : grabs.length === 0 ? (
        <div className="rounded border border-dashed border-zinc-800 py-10 text-center text-zinc-500">
          {t('packDispatch.empty')}
        </div>
      ) : (
        <div className="space-y-3">
          {grabs.map((g) => (
            <GrabGroup
              key={g.downloadId}
              grab={g}
              collapsed={collapsed.has(g.downloadId)}
              onToggle={() => toggleGroup(g.downloadId)}
              magazines={magazinesQ.data ?? []}
              onDetail={setSelected}
              packId={packId}
            />
          ))}
        </div>
      )}

      <DispatchDetailModal
        packId={packId}
        file={selected}
        magazines={magazinesQ.data ?? []}
        onClose={() => setSelected(null)}
      />
    </div>
  )
}

function GrabGroup({
  grab,
  collapsed,
  onToggle,
  magazines,
  onDetail,
  packId,
}: {
  grab: PackGrab
  collapsed: boolean
  onToggle: () => void
  magazines: Magazine[]
  onDetail: (row: PackDispatchFile) => void
  packId: number
}) {
  const { t, i18n } = useTranslation()
  const shortId = grab.downloadId.slice(0, 12)
  const pending = grab.counts.pending_analysis + grab.counts.pending_user + grab.counts.error
  return (
    <div className="rounded border border-zinc-800 overflow-hidden">
      <button
        onClick={onToggle}
        className="w-full flex items-center gap-3 px-3 py-2.5 bg-zinc-900/70 hover:bg-zinc-900 text-left"
      >
        {collapsed ? (
          <ChevronRight className="size-4 text-zinc-500 shrink-0" />
        ) : (
          <ChevronDown className="size-4 text-zinc-400 shrink-0" />
        )}
        <Package className="size-4 text-purple-400 shrink-0" />
        <div className="flex-1 min-w-0">
          <div className="flex items-baseline gap-2 flex-wrap">
            <span className="text-sm font-medium text-zinc-100">Grab</span>
            <span className="text-xs font-mono text-zinc-500">{shortId}</span>
          </div>
          <div className="flex items-center gap-3 text-xs text-zinc-500 mt-0.5 flex-wrap">
            <span className="inline-flex items-center gap-1">
              <FileText className="size-3" />
              {t('packDispatch.fileCount', { count: grab.files.length })}
            </span>
            <span className="inline-flex items-center gap-1">
              <Download className="size-3" />
              {formatSize(grab.totalSize, t)}
            </span>
            <span className="inline-flex items-center gap-1">
              <Clock className="size-3" />
              {formatDate(grab.earliestCreatedAt, i18n.language)}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {pending > 0 && (
            <Badge className="bg-amber-500/20 text-amber-200 border border-amber-500/30">
              {t('packDispatch.pendingCount', { count: pending })}
            </Badge>
          )}
          {grab.counts.imported > 0 && (
            <Badge className="bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
              {t('packDispatch.importedCount', { count: grab.counts.imported })}
            </Badge>
          )}
          {grab.counts.ignored > 0 && (
            <Badge className="bg-zinc-700/40 text-zinc-500">
              {t('packDispatch.ignoredCount', { count: grab.counts.ignored })}
            </Badge>
          )}
        </div>
      </button>
      {!collapsed && (
        <Table>
          <TableHeader>
            <TableRow className="border-zinc-800 hover:bg-transparent">
              <TableHead className="text-zinc-400">{t('packDispatch.file')}</TableHead>
              <TableHead className="text-zinc-400">{t('packDispatch.aiExtract')}</TableHead>
              <TableHead className="text-zinc-400">{t('packs.matchedMagazine')}</TableHead>
              <TableHead className="text-zinc-400">{t('packs.status')}</TableHead>
              <TableHead className="text-zinc-400 text-right">{t('issues.actions')}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {grab.files.map((f) => (
              <DispatchRow
                key={f.id}
                file={f}
                magazines={magazines}
                onDetail={onDetail}
                packId={packId}
              />
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  )
}

function DispatchRow({
  file,
  magazines,
  onDetail,
  packId,
}: {
  file: PackDispatchFile
  magazines: Magazine[]
  onDetail: (row: PackDispatchFile) => void
  packId: number
}) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const ex = file.extractedMetadata

  const reanalyze = useMutation({
    mutationFn: () => reanalyzePackDispatchFile(packId, file.id),
    onMutate: () => {
      toast.loading(t('packDispatch.analyzingFile', { filename: file.filename }), {
        id: `reanalyze-${file.id}`,
      })
    },
    onSuccess: (res) => {
      toast.success(
        t(
          res.confidence === 'confirmed'
            ? 'packDispatch.resultConfirmed'
            : res.confidence === 'rejected'
              ? 'packDispatch.resultRejected'
              : 'packDispatch.resultDoubt',
          { filename: file.filename },
        ),
        { id: `reanalyze-${file.id}` },
      )
      qc.invalidateQueries({ queryKey: ['pack-dispatch', packId] })
    },
    onError: (e: Error) =>
      toast.error(t('packDispatch.failed', { message: e.message }), { id: `reanalyze-${file.id}` }),
  })

  const ignore = useMutation({
    mutationFn: () => resolvePackDispatchFile(packId, file.id, { action: 'ignore' }),
    onSuccess: () => {
      toast.success(t('packDispatch.ignoredToast', { filename: file.filename }))
      qc.invalidateQueries({ queryKey: ['pack-dispatch', packId] })
    },
    onError: (e: Error) => toast.error(t('packDispatch.failed', { message: e.message })),
  })

  // Réimporter : annule l'import (delete issue + placeholder mag vide)
  // puis rouvre le modal pour choisir un autre magazine cible. La row
  // retour est en pending_user → on l'ouvre directement.
  const reimport = useMutation({
    mutationFn: () => unimportPackDispatchFile(packId, file.id),
    onSuccess: (row) => {
      toast.success(t('packDispatch.importCancelled'))
      qc.invalidateQueries({ queryKey: ['pack-dispatch', packId] })
      qc.invalidateQueries({ queryKey: ['magazines'] })
      qc.invalidateQueries({ queryKey: ['magazines-all'] })
      // Ouvre le modal avec le row fraîchement resetté
      onDetail(row)
    },
    onError: (e: Error) => toast.error(t('packDispatch.reimportFailed', { message: e.message })),
  })

  const del = useMutation({
    mutationFn: () => deletePackDispatchFile(packId, file.id),
    onSuccess: () => {
      toast.success(t('packDispatch.rowDeleted'))
      qc.invalidateQueries({ queryKey: ['pack-dispatch', packId] })
    },
    onError: (e: Error) => toast.error(t('packDispatch.failed', { message: e.message })),
  })

  const magTitle =
    file.matchedMagazineTitle ??
    (file.userActionMagazineId != null
      ? magazines.find((m) => m.id === file.userActionMagazineId)?.title ?? '—'
      : '—')

  const pending = isPending(file.status)
  const imported = file.status === 'imported'
  const ignored = file.status === 'ignored'

  return (
    <TableRow className="border-zinc-800 hover:bg-zinc-900/50">
      <TableCell className="align-top">
        <button
          onClick={() => onDetail(file)}
          className="text-left text-zinc-100 hover:text-purple-300 flex items-start gap-2 max-w-md"
        >
          <FileText className="size-4 mt-0.5 shrink-0 text-zinc-500" />
          <span className="truncate text-sm">{file.filename}</span>
        </button>
        {file.errorMessage && (
          <div className="mt-1 flex items-center gap-1 text-xs text-red-400">
            <AlertCircle className="size-3" />
            <span className="truncate max-w-xs">{file.errorMessage}</span>
          </div>
        )}
      </TableCell>

      <TableCell className="align-top">
        {ex ? (
          <div className="text-xs text-zinc-400 space-y-0.5">
            {ex.title && <div className="text-zinc-200">{ex.title}</div>}
            <div className="flex flex-wrap gap-x-2">
              {ex.issue_number != null && <span>{t('packDispatch.issueNumber', { number: ex.issue_number })}</span>}
              {ex.year && (
                <span>
                  {ex.day ? `${String(ex.day).padStart(2, '0')}/` : ''}
                  {ex.month ? `${String(ex.month).padStart(2, '0')}/` : ''}
                  {ex.year}
                </span>
              )}
              {ex.issn && <span className="font-mono">ISSN {ex.issn}</span>}
            </div>
            {ex.source && (
              <div className="text-[10px] text-zinc-600 uppercase tracking-wide">
                via {ex.source}
              </div>
            )}
          </div>
        ) : file.status === 'pending_analysis' ? (
          <div className="flex items-center gap-1 text-xs text-zinc-500">
            <Loader2 className="size-3 animate-spin" />
            {t('packDispatch.status.analyzing')}
          </div>
        ) : (
          <span className="text-xs text-zinc-600">—</span>
        )}
      </TableCell>

      <TableCell className="align-top">
        <div className="text-sm text-zinc-200">{magTitle}</div>
        {file.matchScore != null && (
          <div className="text-[10px] text-zinc-500">
            {file.matchSource ?? '?'} · {file.matchScore.toFixed(0)}%
          </div>
        )}
      </TableCell>

      <TableCell className="align-top">
        <div className="flex flex-col gap-1 items-start">
          <Badge className={STATUS_STYLES[file.status]}>
            {t(STATUS_LABEL_KEYS[file.status])}
          </Badge>
          {file.confidence && <ConfidenceBadge value={file.confidence} />}
        </div>
      </TableCell>

      <TableCell className="text-right align-top">
        <div className="inline-flex items-center gap-1">
          {/* PENDING (analysis / user / error) : Import · Ignore · IA · Del */}
          {pending && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => onDetail(file)}
                className="text-purple-300 border-purple-500/40 hover:bg-purple-500/10"
                title={t('packDispatch.importTooltip')}
              >
                <Upload className="size-3.5" />
                {t('packDispatch.import')}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => ignore.mutate()}
                disabled={ignore.isPending}
                className="text-zinc-300 border-zinc-700 hover:bg-zinc-800"
                title={t('packDispatch.ignoreTooltip')}
              >
                {ignore.isPending ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Ban className="size-3.5" />
                )}
                {t('packDispatch.ignore')}
              </Button>
            </>
          )}

          {/* IMPORTED : Réimporter · IA · Del */}
          {imported && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                if (
                  confirm(t('packDispatch.cancelImportConfirm', { filename: file.filename }))
                )
                  reimport.mutate()
              }}
              disabled={reimport.isPending}
              className="text-amber-300 border-amber-500/40 hover:bg-amber-500/10"
              title={t('packDispatch.reimportTooltip')}
            >
              {reimport.isPending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <RotateCw className="size-3.5" />
              )}
              {t('packDispatch.reimport')}
            </Button>
          )}

          {/* IGNORED : Importer (unignore) · Del */}
          {ignored && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => onDetail(file)}
              className="text-purple-300 border-purple-500/40 hover:bg-purple-500/10"
              title={t('packDispatch.reactivateTooltip')}
            >
              <Upload className="size-3.5" />
              {t('packDispatch.import')}
            </Button>
          )}

          {/* IA — sur tous sauf ignored (pas de sens d'analyser un ignoré) */}
          {!ignored && (
            <Button
              variant="ghost"
              size="icon-xs"
              onClick={() => reanalyze.mutate()}
              disabled={reanalyze.isPending}
              title={
                imported
                  ? t('packDispatch.reanalyzeImportedTooltip')
                  : file.matchedMagazineId
                    ? t('packDispatch.reanalyzeMatchedTooltip')
                    : t('packDispatch.reanalyzeTooltip')
              }
            >
              {reanalyze.isPending ? (
                <Loader2 className="size-3.5 animate-spin text-purple-400" />
              ) : (
                <Sparkles className="size-3.5 text-purple-400" />
              )}
            </Button>
          )}

          <Button
            variant="ghost"
            size="icon-xs"
            onClick={() => {
              if (confirm(t('packDispatch.removeConfirm'))) del.mutate()
            }}
            disabled={del.isPending}
            title={t('packDispatch.removeEntry')}
          >
            <Trash2 className="size-3.5 text-red-400/70" />
          </Button>
        </div>
      </TableCell>
    </TableRow>
  )
}

function DispatchDetailModal({
  packId,
  file,
  magazines,
  onClose,
}: {
  packId: number
  file: PackDispatchFile | null
  magazines: Magazine[]
  onClose: () => void
}) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const [action, setAction] = useState<'assign_existing' | 'create_magazine'>('assign_existing')
  const [magazineId, setMagazineId] = useState<string>('')
  const [newTitle, setNewTitle] = useState('')
  const [newFrequency, setNewFrequency] = useState('weekly')
  const [newIssn, setNewIssn] = useState('')

  const [editMode, setEditMode] = useState(false)
  const [metaTitle, setMetaTitle] = useState('')
  const [metaSubtitle, setMetaSubtitle] = useState('')
  const [metaPrice, setMetaPrice] = useState('')
  const [metaNumber, setMetaNumber] = useState('')
  const [metaYear, setMetaYear] = useState('')
  const [metaMonth, setMetaMonth] = useState('')
  const [metaDay, setMetaDay] = useState('')
  const [metaIssn, setMetaIssn] = useState('')

  const buildMetadataOverrides = (): PackDispatchMetadataOverrides => {
    const orig = file?.extractedMetadata ?? {}
    const overrides: PackDispatchMetadataOverrides = {}
    const title = metaTitle.trim()
    if (title && title !== (orig.title ?? '')) overrides.title = title
    const s = metaSubtitle.trim()
    if (s !== ((orig as { subtitle?: string }).subtitle ?? '')) overrides.subtitle = s || null
    const p = metaPrice.trim()
    if (p !== ((orig as { price?: string }).price ?? '')) overrides.price = p || null
    const n = metaNumber.trim()
    if (n && Number(n) !== (orig.issue_number ?? null)) overrides.issue_number = Number(n)
    const y = metaYear.trim()
    if (y && Number(y) !== (orig.year ?? null)) overrides.year = Number(y)
    const mo = metaMonth.trim()
    if (mo && Number(mo) !== (orig.month ?? null)) overrides.month = Number(mo)
    const d = metaDay.trim()
    if (d && Number(d) !== (orig.day ?? null)) overrides.day = Number(d)
    const is = metaIssn.trim()
    if (is !== (orig.issn ?? '')) overrides.issn = is || null
    return overrides
  }

  const saveMetadataOnly = useMutation({
    mutationFn: () => {
      if (!file) throw new Error('no file')
      const overrides = buildMetadataOverrides()
      if (Object.keys(overrides).length === 0) throw new Error(t('packDispatch.noChange'))
      return updatePackDispatchMetadata(packId, file.id, overrides)
    },
    onSuccess: () => {
      toast.success(t('packDispatch.metadataUpdated'))
      qc.invalidateQueries({ queryKey: ['pack-dispatch', packId] })
      setEditMode(false)
    },
    onError: (e: Error) => toast.error(t('packDispatch.failed', { message: e.message })),
  })

  const resolve = useMutation({
    mutationFn: () => {
      if (!file) throw new Error('no file')
      const overrides = editMode ? buildMetadataOverrides() : undefined
      const withOverrides =
        overrides && Object.keys(overrides).length > 0
          ? { metadataOverrides: overrides }
          : {}
      if (action === 'assign_existing') {
        if (!magazineId) throw new Error(t('packDispatch.selectMagazine'))
        return resolvePackDispatchFile(packId, file.id, {
          action: 'assign_existing',
          magazineId: Number(magazineId),
          ...withOverrides,
        })
      }
      const title = newTitle.trim()
      if (!title) throw new Error(t('packDispatch.newTitleRequired'))
      return resolvePackDispatchFile(packId, file.id, {
        action: 'create_magazine',
        magazineData: {
          title,
          frequency: newFrequency,
          issn: newIssn.trim() || null,
        },
        ...withOverrides,
      })
    },
    onMutate: () => {
      // Toast persistant — l'import peut prendre 30-60s (IA enrichment,
      // fetch cover, file copy). Sans feedback, le user voit juste un
      // spinner statique.
      toast.loading(t('packDispatch.importing'), {
        id: `resolve-${file?.id ?? 'x'}`,
      })
    },
    onSuccess: () => {
      toast.success(t('packDispatch.importDone'), { id: `resolve-${file?.id ?? 'x'}` })
      qc.invalidateQueries({ queryKey: ['pack-dispatch', packId] })
      qc.invalidateQueries({ queryKey: ['magazines'] })
      qc.invalidateQueries({ queryKey: ['magazines-all'] })
      onClose()
    },
    onError: (e: Error) =>
      toast.error(t('packDispatch.failed', { message: e.message }), { id: `resolve-${file?.id ?? 'x'}` }),
  })

  // Pré-remplit à chaque changement de fichier (useEffect + file.id
  // évite le bug useMemo qui ne trigger pas les setState).
  useEffect(() => {
    if (!file) return
    setEditMode(false)
    const ex = (file.extractedMetadata ?? {}) as {
      title?: string
      subtitle?: string
      price?: string
      issue_number?: number
      year?: number
      month?: number
      day?: number
      issn?: string
    }
    setMetaTitle(ex.title ?? '')
    setMetaSubtitle(ex.subtitle ?? '')
    setMetaPrice(ex.price ?? '')
    setMetaNumber(ex.issue_number != null ? String(ex.issue_number) : '')
    setMetaYear(ex.year != null ? String(ex.year) : '')
    setMetaMonth(ex.month != null ? String(ex.month) : '')
    setMetaDay(ex.day != null ? String(ex.day) : '')
    setMetaIssn(ex.issn ?? '')
    if (file.matchedMagazineId) {
      setAction('assign_existing')
      setMagazineId(String(file.matchedMagazineId))
    } else if (file.proposedMagazineData?.title) {
      setAction('create_magazine')
      setNewTitle(file.proposedMagazineData.title)
      setNewFrequency(file.proposedMagazineData.frequency ?? 'weekly')
      setNewIssn(file.proposedMagazineData.issn ?? '')
    } else {
      setAction('assign_existing')
      setMagazineId('')
      setNewTitle(ex.title ?? '')
    }
  }, [file?.id])

  if (!file) return null

  const ex = file.extractedMetadata
  // Un fichier importé n'est pas actionnable via ce modal — pour le
  // ré-importer il faut passer par le bouton Ré-importer de la row.
  const canResolve = isPending(file.status) || file.status === 'ignored'

  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="sm:max-w-2xl bg-zinc-950 border-zinc-800 max-h-[90vh] flex flex-col">
        <DialogHeader>
          <DialogTitle className="text-zinc-100 flex items-center gap-2">
            <FileText className="size-5 text-purple-400" />
            <span className="truncate">{file.filename}</span>
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-4 overflow-y-auto flex-1 pr-1">
          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <div className="text-xs uppercase tracking-wide text-zinc-500">
                {editMode ? t('packDispatch.editingMetadata') : t('packDispatch.aiAnalysis')}
              </div>
              {canResolve && (
                <div className="flex items-center gap-1.5">
                  {editMode && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => saveMetadataOnly.mutate()}
                      disabled={saveMetadataOnly.isPending}
                    >
                      {saveMetadataOnly.isPending ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Check className="size-3.5" />
                      )}
                      {t('common.save')}
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setEditMode((v) => !v)}
                  >
                    {editMode ? t('common.cancel') : t('packDispatch.edit')}
                  </Button>
                </div>
              )}
            </div>
            {editMode ? (
              <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3 grid grid-cols-2 gap-2 text-sm">
                <div className="col-span-2">
                  <MetaEdit label={t('issues.editTitle')} value={metaTitle} onChange={setMetaTitle} />
                </div>
                <div className="col-span-2">
                  <MetaEdit label={t('packDispatch.subtitle')} value={metaSubtitle} onChange={setMetaSubtitle} />
                </div>
                <MetaEdit label={t('issues.editNumber')} value={metaNumber} onChange={setMetaNumber} numeric />
                <MetaEdit label={t('packDispatch.price')} value={metaPrice} onChange={setMetaPrice} placeholder={t('packDispatch.pricePlaceholder')} />
                <MetaEdit label={t('issues.editYear')} value={metaYear} onChange={setMetaYear} numeric />
                <MetaEdit label={t('issues.editMonth')} value={metaMonth} onChange={setMetaMonth} numeric />
                <MetaEdit label={t('issues.editDay')} value={metaDay} onChange={setMetaDay} numeric />
                <MetaEdit label="ISSN" value={metaIssn} onChange={setMetaIssn} placeholder="1234-5678" />
              </div>
            ) : (
              <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3 grid grid-cols-2 gap-2 text-sm">
                <div className="col-span-2">
                  <Field label={t('packDispatch.extractedTitle')} value={ex?.title} />
                </div>
                {(ex as { subtitle?: string })?.subtitle && (
                  <div className="col-span-2">
                    <Field label={t('packDispatch.subtitle')} value={(ex as { subtitle?: string }).subtitle} />
                  </div>
                )}
                <Field label={t('issues.editNumber')} value={ex?.issue_number ?? '—'} />
                <Field label={t('packDispatch.price')} value={(ex as { price?: string })?.price ?? '—'} />
                <Field label={t('issues.editYear')} value={ex?.year ?? '—'} />
                <Field label={t('issues.editMonth')} value={ex?.month ?? '—'} />
                <Field label={t('issues.editDay')} value={ex?.day ?? '—'} />
                <Field label="ISSN" value={ex?.issn ?? '—'} />
                <Field label={t('packs.source')} value={ex?.source ?? '—'} />
                <Field label={t('packDispatch.aiRun')} value={file.aiRunId ?? '—'} />
              </div>
            )}
            {file.matchedMagazineId && !editMode && (
              <div className="rounded bg-emerald-500/10 border border-emerald-500/30 p-2 text-xs text-emerald-300 flex items-center gap-2 flex-wrap">
                <Check className="size-3.5" />
                {t('packDispatch.autoMatch')} <strong>{file.matchedMagazineTitle}</strong>{' '}
                ({file.matchSource} · {file.matchScore?.toFixed(0)}%)
                {file.confidence && <ConfidenceBadge value={file.confidence} />}
              </div>
            )}
            {!file.matchedMagazineId && file.confidence && !editMode && (
              <div className="flex items-center gap-2">
                <ConfidenceBadge value={file.confidence} />
                <span className="text-xs text-zinc-500">
                  {file.confidence === 'rejected'
                    ? t('packDispatch.unreliableHint')
                    : t('packDispatch.needsReview')}
                </span>
              </div>
            )}
          </section>

          {canResolve && (
            <section className="space-y-2">
              <div className="text-xs uppercase tracking-wide text-zinc-500">
                Action
              </div>

              <div className="flex flex-wrap gap-2">
                <Button
                  variant={action === 'assign_existing' ? 'default' : 'outline'}
                  size="sm"
                  onClick={() => setAction('assign_existing')}
                  className={action === 'assign_existing' ? 'bg-[#7C3AED] hover:bg-[#6D28D9]' : ''}
                >
                  {t('packDispatch.assignExisting')}
                </Button>
                <Button
                  variant={action === 'create_magazine' ? 'default' : 'outline'}
                  size="sm"
                  onClick={() => setAction('create_magazine')}
                  className={action === 'create_magazine' ? 'bg-[#7C3AED] hover:bg-[#6D28D9]' : ''}
                >
                  {t('packDispatch.createNew')}
                </Button>
              </div>

              {action === 'assign_existing' ? (
                <div className="grid gap-1.5">
                  <label className="text-xs text-zinc-400">{t('packDispatch.targetMagazine')}</label>
                  <Select value={magazineId} onValueChange={setMagazineId}>
                    <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100">
                      <SelectValue placeholder={t('packDispatch.selectPlaceholder')} />
                    </SelectTrigger>
                    <SelectContent className="max-h-[300px]">
                      {magazines.map((m) => (
                        <SelectItem key={m.id} value={String(m.id)}>
                          {m.title}
                          {m.isPlaceholder && ' (placeholder)'}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              ) : (
                <div className="grid gap-2">
                  <div className="grid gap-1.5">
                    <label className="text-xs text-zinc-400">{t('issues.editTitle')}</label>
                    <Input
                      value={newTitle}
                      onChange={(e) => setNewTitle(e.target.value)}
                      className="bg-zinc-900 border-zinc-700 text-zinc-100"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div className="grid gap-1.5">
                      <label className="text-xs text-zinc-400">{t('addMagazine.frequency')}</label>
                      <Select value={newFrequency} onValueChange={setNewFrequency}>
                        <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="daily">{t('addMagazine.daily')}</SelectItem>
                          <SelectItem value="weekly">{t('addMagazine.weekly')}</SelectItem>
                          <SelectItem value="biweekly">{t('addMagazine.biweekly')}</SelectItem>
                          <SelectItem value="monthly">{t('addMagazine.monthly')}</SelectItem>
                          <SelectItem value="bimonthly">{t('addMagazine.bimonthly')}</SelectItem>
                          <SelectItem value="quarterly">{t('addMagazine.quarterly')}</SelectItem>
                          <SelectItem value="annual">{t('addMagazine.annual')}</SelectItem>
                          <SelectItem value="irregular">{t('addMagazine.irregular')}</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="grid gap-1.5">
                      <label className="text-xs text-zinc-400">ISSN</label>
                      <Input
                        value={newIssn}
                        onChange={(e) => setNewIssn(e.target.value)}
                        placeholder="1234-5678"
                        className="bg-zinc-900 border-zinc-700 text-zinc-100 font-mono"
                      />
                    </div>
                  </div>
                  <p className="text-xs text-zinc-500">
                    {t('packDispatch.inheritedFromPack')}
                  </p>
                </div>
              )}
            </section>
          )}

          <section className="space-y-1 text-xs text-zinc-500">
            <div className="flex items-center gap-1.5">
              <Clock className="size-3" />
              {t('packDispatch.createdAt', { date: new Date(file.createdAt).toLocaleString(i18n.language) })}
            </div>
            {file.analyzedAt && (
              <div className="flex items-center gap-1.5">
                <ChevronDown className="size-3" />
                {t('packDispatch.analyzedAt', { date: new Date(file.analyzedAt).toLocaleString(i18n.language) })}
              </div>
            )}
            {file.resolvedAt && (
              <div className="flex items-center gap-1.5">
                <Check className="size-3" />
                {t('packDispatch.resolvedAt', { date: new Date(file.resolvedAt).toLocaleString(i18n.language) })}
              </div>
            )}
          </section>
        </div>

        <DialogFooter className="pt-4 border-t border-zinc-800">
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
          {canResolve && (
            <Button
              onClick={() => resolve.mutate()}
              disabled={resolve.isPending}
              className="bg-[#7C3AED] hover:bg-[#6D28D9]"
            >
              {resolve.isPending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Check className="size-3.5" />
              )}
              {t('packDispatch.validate')}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function Field({ label, value }: { label: string; value: unknown }) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-wide text-zinc-500">{label}</div>
      <div className="text-zinc-200 truncate">
        {value === '' || value == null ? '—' : String(value)}
      </div>
    </div>
  )
}

function ConfidenceBadge({ value }: { value: 'confirmed' | 'doubt' | 'rejected' }) {
  const { t } = useTranslation()
  const cfg = {
    confirmed: {
      Icon: ShieldCheck,
      cls: 'text-emerald-400',
      title: t('packDispatch.confidence.confirmed'),
    },
    doubt: {
      Icon: ShieldAlert,
      cls: 'text-amber-400',
      title: t('packDispatch.confidence.doubt'),
    },
    rejected: {
      Icon: ShieldX,
      cls: 'text-red-400',
      title: t('packDispatch.confidence.rejected'),
    },
  }[value]
  const { Icon } = cfg
  return (
    <span title={cfg.title} className="inline-flex">
      <Icon className={`size-4 ${cfg.cls}`} strokeWidth={2.25} />
    </span>
  )
}

function MetaEdit({
  label,
  value,
  onChange,
  numeric,
  placeholder,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  numeric?: boolean
  placeholder?: string
}) {
  return (
    <div>
      <label className="text-[10px] uppercase tracking-wide text-zinc-500">{label}</label>
      <Input
        value={value}
        onChange={(e) => {
          const v = e.target.value
          if (numeric) {
            if (v === '' || /^\d+$/.test(v)) onChange(v)
          } else {
            onChange(v)
          }
        }}
        placeholder={placeholder}
        className="h-7 bg-zinc-900 border-zinc-700 text-zinc-100 text-sm"
      />
    </div>
  )
}
