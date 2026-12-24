import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Loader2, Sparkles, X, Crop } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { AICropSelectorModal } from '@/components/AICropSelectorModal'
import { getMagazineCrop, refreshBatch } from '@/api/ai'
import type { Issue } from '@/api/issues'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Switch } from '@/components/ui/switch'

/** Modal chosen by the user when they want to bulk-refresh a
 *  magazine's issues with the full stack of enrichment layers.
 *
 *  Toggles map 1:1 to backend `include_metadata` / `include_ai_text`
 *  / `include_ai_vision`. Issue list is filtered client-side to
 *  those with a file (no file = nothing to OCR).
 */
interface AIRefreshModalProps {
  open: boolean
  onClose: () => void
  magazineId: number
  magazineTitle: string
  issues: Issue[]
  onDone?: () => void
}

export function AIRefreshModal({
  open,
  onClose,
  magazineId,
  magazineTitle,
  issues,
  onDone,
}: AIRefreshModalProps) {
  const { t } = useTranslation()
  const [includeMetadata, setIncludeMetadata] = useState(true)
  const [includeAiText, setIncludeAiText] = useState(true)
  const [includeAiVision, setIncludeAiVision] = useState(true)
  const [includePythonOcr, setIncludePythonOcr] = useState(true)
  const [includeAiArbiter, setIncludeAiArbiter] = useState(true)
  const [applyResult, setApplyResult] = useState(true)
  const [force, setForce] = useState(true)
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set())
  const [cropOpen, setCropOpen] = useState(false)

  // Show whether the magazine currently has a custom crop configured.
  const cropQ = useQuery({
    queryKey: ['ai-crop', magazineId],
    queryFn: () => getMagazineCrop(magazineId),
    enabled: open,
  })
  const zoneCount = cropQ.data?.zones?.length ?? 0
  const hasCustomCrop = zoneCount > 0

  // Only offer issues that have a file — text-only enrichment CAN
  // work without a file but the user's mental model is "re-analyze
  // downloaded issues". Empty-file issues get quietly excluded.
  const analysable = useMemo(
    () => issues.filter((i) => i.file != null),
    [issues],
  )

  const allSelected =
    analysable.length > 0 && selectedIds.size === analysable.length
  const noneSelected = selectedIds.size === 0

  function toggleAll() {
    if (allSelected) setSelectedIds(new Set())
    else setSelectedIds(new Set(analysable.map((i) => i.id)))
  }
  function toggleOne(id: number) {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const mutation = useMutation({
    mutationFn: () =>
      refreshBatch(magazineId, {
        issueIds: Array.from(selectedIds),
        includeMetadata,
        includeAiText,
        includeAiVision,
        includePythonOcr,
        includeAiArbiter,
        applyResult,
        force,
      }),
    onSuccess: (res) => {
      const skipped = res.skippedNoFile?.length ?? 0
      const bits = [
        t('aiRefresh.queued', { count: res.queued }),
        skipped > 0 ? t('aiRefresh.skipped', { count: skipped }) : null,
      ].filter(Boolean).join(' · ')
      toast.success(
        t('aiRefresh.started', { details: bits }),
        { duration: 10000 },
      )
      onDone?.()
      onClose()
    },
    onError: (e: Error) => toast.error(t('aiRefresh.failed', { message: e.message })),
  })

  const canRun =
    !mutation.isPending &&
    (includeMetadata || includeAiText || includeAiVision || includePythonOcr) &&
    !noneSelected

  return (
    <Dialog open={open} onOpenChange={(v) => { if (!v) onClose() }}>
      <DialogContent className="sm:max-w-2xl bg-zinc-950 border-zinc-800 max-h-[90vh] flex flex-col">
        <DialogHeader>
          <DialogTitle className="text-zinc-100 flex items-center gap-2">
            <Sparkles className="size-5 text-purple-400" />
            {t('aiRefresh.title', { title: magazineTitle })}
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-5 overflow-y-auto flex-1 pr-1">
          {/* --- Pipeline steps ------------------------------ */}
          <div className="space-y-2">
            <div className="text-xs uppercase tracking-wide text-zinc-500">
              {t('aiRefresh.pipelineSteps')}
            </div>
            <SourceRow
              step="1"
              label={t('aiRefresh.metadataLabel')}
              hint={t('aiRefresh.metadataHint')}
              checked={includeMetadata}
              onChange={setIncludeMetadata}
            />
            <SourceRow
              step="2"
              label={t('aiRefresh.aiTextLabel')}
              hint={t('aiRefresh.aiTextHint')}
              checked={includeAiText}
              onChange={setIncludeAiText}
            />
            <SourceRow
              step="3"
              label={t('aiRefresh.pythonOcrLabel')}
              hint={t('aiRefresh.pythonOcrHint')}
              checked={includePythonOcr}
              onChange={setIncludePythonOcr}
            />
            <SourceRow
              step="4"
              label={t('aiRefresh.visionLabel')}
              hint={t('aiRefresh.visionHint')}
              checked={includeAiVision}
              onChange={setIncludeAiVision}
            />
            <SourceRow
              step="5"
              label={t('aiRefresh.arbiterLabel')}
              hint={t('aiRefresh.arbiterHint')}
              checked={includeAiArbiter}
              onChange={setIncludeAiArbiter}
            />
          </div>

          {/* --- Zone vision custom ------------------------------ */}
          <div className="space-y-2">
            <div className="text-xs uppercase tracking-wide text-zinc-500">
              {t('aiRefresh.zoneHeading')}
            </div>
            <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3 flex items-center justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="text-sm text-zinc-100">
                  {hasCustomCrop
                    ? t('aiRefresh.zonesDefined', { count: zoneCount })
                    : t('aiRefresh.noCustomZone')}
                </div>
                <div className="text-xs text-zinc-500">
                  {hasCustomCrop
                    ? t('aiRefresh.zonesUsed')
                    : t('aiRefresh.zonesNone')}
                </div>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setCropOpen(true)}
                disabled={!includeAiVision}
              >
                <Crop className="size-4" />
                {hasCustomCrop ? t('common.edit') : t('aiRefresh.define')}
              </Button>
            </div>
          </div>

          {/* --- Autorité + cache -------------------------------- */}
          <div className="space-y-2">
            <div className="text-xs uppercase tracking-wide text-zinc-500">
              {t('aiRefresh.authority')}
            </div>
            <SourceRow
              label={t('aiRefresh.applyLabel')}
              hint={t('aiRefresh.applyHint')}
              checked={applyResult}
              onChange={setApplyResult}
            />
            <SourceRow
              label={t('aiRefresh.forceLabel')}
              hint={t('aiRefresh.forceHint')}
              checked={force}
              onChange={setForce}
            />
          </div>

          {/* --- Issues ----------------------------------------- */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <div className="text-xs uppercase tracking-wide text-zinc-500">
                {t('aiRefresh.issuesToReview', {
                  selected: selectedIds.size,
                  total: analysable.length,
                })}
              </div>
              <button
                type="button"
                onClick={toggleAll}
                className="text-xs text-purple-400 hover:text-purple-300"
                disabled={analysable.length === 0}
              >
                {allSelected ? t('aiRefresh.deselectAll') : t('aiRefresh.selectAll')}
              </button>
            </div>

            {analysable.length === 0 ? (
              <p className="text-sm text-zinc-500 italic px-2 py-3">
                {t('aiRefresh.noIssues')}
              </p>
            ) : (
              <div className="rounded border border-zinc-800 divide-y divide-zinc-800 max-h-64 overflow-y-auto">
                {analysable.map((iss) => {
                  const selected = selectedIds.has(iss.id)
                  return (
                    <label
                      key={iss.id}
                      className={
                        'flex items-center gap-3 px-3 py-2 cursor-pointer hover:bg-zinc-900/60 ' +
                        (selected ? 'bg-zinc-900/40' : '')
                      }
                    >
                      <input
                        type="checkbox"
                        checked={selected}
                        onChange={() => toggleOne(iss.id)}
                        className="size-4 rounded border-zinc-600 bg-zinc-900 accent-purple-500"
                      />
                      <div className="flex-1 min-w-0">
                        <div className="text-sm text-zinc-100 truncate">
                          #{iss.number ?? '?'}{' '}
                          {iss.year && (
                            <span className="text-zinc-500">
                              ({iss.year}{iss.month ? `-${String(iss.month).padStart(2, '0')}` : ''})
                            </span>
                          )}
                        </div>
                      </div>
                    </label>
                  )
                })}
              </div>
            )}
          </div>

          {/* --- Warning --------------------------------------- */}
          {includeAiVision && selectedIds.size > 5 && (
            <div className="rounded border border-amber-800/40 bg-amber-950/20 p-3 text-xs text-amber-300">
              {t('aiRefresh.visionWarning', { count: selectedIds.size })}
            </div>
          )}
        </div>

        <DialogFooter className="pt-4 border-t border-zinc-800">
          <Button variant="outline" onClick={onClose} disabled={mutation.isPending}>
            <X className="size-4" />
            {t('common.cancel')}
          </Button>
          <Button onClick={() => mutation.mutate()} disabled={!canRun}>
            {mutation.isPending ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Sparkles className="size-4" />
            )}
            {t('aiRefresh.run', { count: selectedIds.size })}
          </Button>
        </DialogFooter>
      </DialogContent>

      {/* Modal enfant — sélecteur visuel de zone. Refresh la query
          crop après save pour que le hint « Zone custom définie »
          bascule sans reload. */}
      <AICropSelectorModal
        open={cropOpen}
        onClose={() => setCropOpen(false)}
        magazineId={magazineId}
        magazineTitle={magazineTitle}
        onSaved={() => cropQ.refetch()}
      />
    </Dialog>
  )
}

function SourceRow({
  step,
  label,
  hint,
  checked,
  onChange,
}: {
  step?: string
  label: string
  hint: string
  checked: boolean
  onChange: (v: boolean) => void
}) {
  return (
    <div className="flex items-start justify-between gap-3 rounded border border-zinc-800 bg-zinc-900/40 px-3 py-2">
      {step && (
        <div className="mt-0.5 shrink-0 size-6 rounded-full bg-purple-500/15 border border-purple-500/30 text-purple-300 text-xs font-medium flex items-center justify-center">
          {step}
        </div>
      )}
      <div className="min-w-0 flex-1">
        <div className="text-sm text-zinc-100">{label}</div>
        <div className="text-xs text-zinc-500">{hint}</div>
      </div>
      <Switch checked={checked} onCheckedChange={(v) => onChange(v === true)} />
    </div>
  )
}
