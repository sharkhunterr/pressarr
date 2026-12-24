import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Save,
  Loader2,
  CheckCircle2,
  XCircle,
  Sparkles,
  FlaskConical,
  Info,
} from 'lucide-react'
import { toast } from 'sonner'
import { Trans, useTranslation } from 'react-i18next'

import {
  getAISettings,
  probeOllamaModels,
  probePythonOCREngines,
  saveAISettings,
  type AISettings,
  type OllamaModelsProbe,
  type PythonOCRProbeEntry,
} from '@/api/ai'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { EDITION_LANGUAGES, languageName } from '@/lib/editionLanguages'
import { ExperimentalBadge, ExperimentalNotice } from '@/components/ExperimentalBadge'

/** Local editable copy — every field non-optional so React inputs
 *  stay controlled. Populated from the server via `useEffect`, dumped
 *  back on Save. */
type LocalState = AISettings

const DEFAULT: LocalState = {
  ollamaUrl: 'http://localhost:11434',
  ollamaTimeoutS: 300,
  enrichmentEnabled: false,
  enrichmentMode: 'remplace',
  enrichmentVisionPages: [1],
  enrichmentVisionCrop: 'full',
  pythonOcrEnabled: true,
  pythonOcrEngine: 'easyocr',
  visionSkipIfPyocrGe: 0,
  saveRunCrops: false,
  textModel: 'mistral:7b',
  visionModel: 'minicpm-v:8b',
  torrentModel: null,
  arbiterModel: null,
  textPrompt: '',
  visionPrompt: '',
  arbiterPrompt: '',
  rankerEnabled: false,
  rankerMode: 'ai_advisory',
  rankerBatchSize: 5,
  rankerTopK: 15,
  rankerConfidenceThreshold: 0.6,
  rankerPrompt: '',
  wantedSearchEditionLanguage: '',
  wantedSearchEnabled: true,
  wantedSearchAutoGrabEnabled: false,
  wantedSearchAutoGrabThreshold: 78,
  wantedSearchMinTitleMatch: 80,
  wantedSearchMinPythonScore: 55,
  wantedSearchIntervalMinutes: 240,
  wantedSearchCooldownHours: 12,
  wantedSearchMaxPerCycle: 30,
  wantedSearchQueryTemplates: [
    '{title} N{number}',
    '{title} N°{number}',
    '{title} #{number}',
    '{title} {year} {month_pad} {day_pad}',
    '{title} {day_pad} {month_pad} {year}',
    '{title} {day_pad}-{month_pad}-{year}',
    '{title} {day_pad}/{month_pad}/{year}',
    '{title} {month_pad}-{day_pad}-{year}',
    '{title} {day_pad} {month_fr} {year}',
    '{title} {day_pad} {month_en} {year}',
    '{title} {month_fr} {year}',
  ],
}

export default function AISettingsPage() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const [local, setLocal] = useState<LocalState>(DEFAULT)
  const [pagesStr, setPagesStr] = useState('1')
  const [probe, setProbe] = useState<OllamaModelsProbe | null>(null)
  const [probing, setProbing] = useState(false)

  const { data: serverSettings, isLoading } = useQuery({
    queryKey: ['aiSettings'],
    queryFn: getAISettings,
  })

  // Sync server → local exactly once when the query resolves. Using
  // `select` for this side-effect caused an infinite render loop
  // (setState inside render). useEffect isolates it to post-render.
  const [initialised, setInitialised] = useState(false)
  useEffect(() => {
    if (!serverSettings || initialised) return
    setLocal(serverSettings)
    setPagesStr((serverSettings.enrichmentVisionPages ?? [1]).join(', '))
    setInitialised(true)
    // Auto-probe silencieux au load : le probe backend cache la
    // liste des modèles Ollama (~1 s à froid, ~50 ms warm), donc
    // pas de blocage UI perceptible. Fait que les sélecteurs de
    // modèle s'ouvrent DIRECTEMENT en dropdown, sans obliger
    // l'user à cliquer « Test » avant de choisir.
    runProbe(serverSettings.ollamaUrl)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [serverSettings, initialised])

  async function runProbe(url?: string) {
    setProbing(true)
    try {
      const p = await probeOllamaModels(url ?? local.ollamaUrl)
      setProbe(p)
    } catch (e) {
      setProbe({
        reachable: false,
        url: url ?? local.ollamaUrl,
        models: [],
        error: (e as Error).message,
      })
    } finally {
      setProbing(false)
    }
  }

  const saveMutation = useMutation({
    mutationFn: (payload: Partial<AISettings>) => saveAISettings(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['aiSettings'] })
      toast.success(t('aiSettings.saved'))
      // Pas de re-probe automatique — l'utilisateur clique
      // « Test » s'il veut vérifier après un changement d'URL.
    },
    onError: (e: Error) => toast.error(t('aiSettings.saveError', { message: e.message })),
  })

  function commit() {
    const pages = pagesStr
      .split(',')
      .map((x) => x.trim())
      .filter((x) => x !== '')
      .map((x) => Number(x))
      .filter((n) => Number.isInteger(n) && n !== 0)
    saveMutation.mutate({ ...local, enrichmentVisionPages: pages })
  }

  const models = probe?.models ?? []
  const reachable = probe?.reachable ?? false

  if (isLoading) {
    return (
      <div className="p-4 lg:p-8 text-zinc-400">{t('common.loading')}</div>
    )
  }

  // Comparaison stable local vs serveur pour détecter les modifications
  // non sauvegardées. Sert à surligner le bouton Enregistrer + afficher
  // un badge quand l'user a modifié un champ sans cliquer Save (source
  // du bug « j'ai changé la valeur mais rien n'a pris » — l'user
  // oubliait le clic Enregistrer).
  const isDirty = serverSettings != null
    ? JSON.stringify({ ...serverSettings }) !== JSON.stringify({
        ...local,
        enrichmentVisionPages: pagesStr
          .split(',').map((x) => x.trim()).filter(Boolean).map(Number)
          .filter((n) => Number.isInteger(n) && n !== 0),
      })
    : false

  return (
    <div className="p-4 lg:p-8">
      {/* --- Page header --------------------------------------- */}
      <div className="sticky top-0 z-10 -mx-4 lg:-mx-8 px-4 lg:px-8 py-3 mb-4 bg-zinc-950/95 backdrop-blur border-b border-zinc-800 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Sparkles className="size-6 text-purple-400" />
          <h1 className="text-2xl font-bold text-zinc-100">
            {t('aiSettings.title')}
          </h1>
          <ExperimentalBadge />
          {isDirty && (
            <span className="text-xs px-2 py-0.5 rounded border border-amber-500/40 bg-amber-500/10 text-amber-300 animate-pulse">
              {t('aiSettings.unsaved')}
            </span>
          )}
        </div>
        <Button
          onClick={commit}
          disabled={saveMutation.isPending || !isDirty}
          variant={isDirty ? 'default' : 'outline'}
          className={isDirty ? 'ring-2 ring-amber-500/50' : ''}
        >
          {saveMutation.isPending ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <Save className="size-4" />
          )}
          {t('common.save')}
        </Button>
      </div>

      <p className="text-sm text-zinc-400 mb-6">
        {t('aiSettings.intro')}
      </p>

      <div className="mb-6">
        <ExperimentalNotice>{t('experimental.ai')}</ExperimentalNotice>
      </div>

      <div className="grid gap-6">
        {/* --- Ollama connection ------------------------------ */}
        <Card className="bg-zinc-950 border-zinc-800">
          <CardHeader>
            <CardTitle className="text-zinc-100">{t('aiSettings.ollamaServer')}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-1.5">
              <label className="text-sm font-medium text-zinc-300">
                {t('aiSettings.serverUrl')}
              </label>
              <Input
                value={local.ollamaUrl}
                onChange={(e) => setLocal({ ...local, ollamaUrl: e.target.value })}
                placeholder="http://192.168.1.24:11434"
                className="bg-zinc-900 border-zinc-700 text-zinc-100"
              />
              <p className="text-xs text-zinc-500">
                <Trans
                  i18nKey="aiSettings.pullHint"
                  components={{ code: <code className="text-zinc-300 bg-zinc-900 px-1 py-0.5 rounded" /> }}
                />
              </p>
            </div>

            <div className="grid gap-1.5">
              <label className="text-sm font-medium text-zinc-300">
                {t('aiSettings.timeout')}
              </label>
              <Input
                type="number"
                value={local.ollamaTimeoutS}
                onChange={(e) =>
                  setLocal({ ...local, ollamaTimeoutS: Number(e.target.value) })
                }
                className="bg-zinc-900 border-zinc-700 text-zinc-100 w-40"
              />
            </div>

            <div className="flex items-center gap-3">
              <Button
                variant="outline"
                onClick={() => runProbe(local.ollamaUrl)}
                disabled={probing}
              >
                {probing ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <FlaskConical className="size-4" />
                )}
                {t('aiSettings.testConnection')}
              </Button>

              {probe && (
                <div className="flex items-center gap-2 text-sm">
                  {reachable ? (
                    <>
                      <CheckCircle2 className="size-4 text-emerald-400" />
                      <span className="text-zinc-300">
                        {t('aiSettings.modelsDetected', { count: models.length })}
                      </span>
                    </>
                  ) : (
                    <>
                      <XCircle className="size-4 text-rose-400" />
                      <span className="text-zinc-300">
                        {t('aiSettings.unreachable', {
                          error: probe.error ?? t('aiSettings.noResponse'),
                        })}
                      </span>
                    </>
                  )}
                </div>
              )}
            </div>

            {reachable && models.length > 0 && (
              <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3">
                <div className="text-xs uppercase tracking-wide text-zinc-500 mb-2">
                  {t('aiSettings.availableModels')}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {models.map((m) => (
                    <span
                      key={m}
                      className="text-xs px-2 py-1 rounded bg-zinc-800 text-zinc-300 font-mono"
                    >
                      {m}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        {/* --- Enrichment ------------------------------------- */}
        <Card className="bg-zinc-950 border-zinc-800">
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="text-zinc-100">
                {t('aiSettings.enrichmentTitle')}
              </CardTitle>
              <Switch
                checked={local.enrichmentEnabled}
                onCheckedChange={(v) =>
                  setLocal({ ...local, enrichmentEnabled: v === true })
                }
              />
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-xs text-zinc-500 -mt-2">
              {t('aiSettings.pipeline')}
            </p>

            <div className="grid sm:grid-cols-2 gap-4">
              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.defaultModel')}
                </label>
                <ModelSelect
                  value={local.textModel}
                  onChange={(v) => setLocal({ ...local, textModel: v })}
                  models={models}
                  placeholder="mistral:7b"
                />
                <p className="text-xs text-zinc-500">
                  {t('aiSettings.defaultModelHint')}
                </p>
              </div>
              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.visionModel')}
                </label>
                <ModelSelect
                  value={local.visionModel}
                  onChange={(v) => setLocal({ ...local, visionModel: v })}
                  models={models}
                  placeholder="minicpm-v:8b"
                />
              </div>
            </div>

            {/* Per-step overrides. Vide → tombe sur le modèle par
                défaut ci-dessus. Séparer les modèles permet de mettre
                un gros modèle sur l'arbitre (qwen3:8b) et garder un
                modèle rapide pour l'analyse torrent (mistral:7b). */}
            <div className="grid sm:grid-cols-2 gap-4">
              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.torrentModel')}
                </label>
                <OverrideModelSelect
                  value={local.torrentModel}
                  onChange={(v) => setLocal({ ...local, torrentModel: v })}
                  models={models}
                  fallback={local.textModel}
                />
                <p className="text-xs text-zinc-500">
                  {t('aiSettings.torrentModelHint')}
                </p>
              </div>
              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.arbiterModel')}
                </label>
                <OverrideModelSelect
                  value={local.arbiterModel}
                  onChange={(v) => setLocal({ ...local, arbiterModel: v })}
                  models={models}
                  fallback={local.textModel}
                />
                <p className="text-xs text-zinc-500">
                  {t('aiSettings.arbiterModelHint')}
                </p>
              </div>
            </div>

            <div className="grid sm:grid-cols-2 gap-4">
              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.authority')}
                </label>
                <Select
                  value={local.enrichmentMode}
                  onValueChange={(v: 'remplace' | 'complete' | 'propose') =>
                    setLocal({ ...local, enrichmentMode: v })
                  }
                >
                  <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="remplace">
                      {t('aiSettings.modeReplace')}
                    </SelectItem>
                    <SelectItem value="complete">
                      {t('aiSettings.modeComplete')}
                    </SelectItem>
                    <SelectItem value="propose">
                      {t('aiSettings.modePropose')}
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.visionPages')}
                </label>
                <Input
                  value={pagesStr}
                  onChange={(e) => setPagesStr(e.target.value)}
                  placeholder="1, -1"
                  className="bg-zinc-900 border-zinc-700 text-zinc-100"
                />
                <p className="text-xs text-zinc-500">
                  <Trans i18nKey="aiSettings.visionPagesHint" components={{ code: <code /> }} />
                </p>
              </div>
            </div>

            {/* Crop zone : chaque layout de magazine met le N° à un endroit
                différent. L'user choisit selon son cas. */}
            <div className="grid gap-1.5">
              <label className="text-sm font-medium text-zinc-300">
                {t('aiSettings.cropArea')}
              </label>
              <Select
                value={local.enrichmentVisionCrop}
                onValueChange={(v: 'full' | 'top' | 'bottom' | 'top_bottom') =>
                  setLocal({ ...local, enrichmentVisionCrop: v })
                }
              >
                <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="full">
                    {t('aiSettings.cropFull')}
                  </SelectItem>
                  <SelectItem value="top">
                    {t('aiSettings.cropTop')}
                  </SelectItem>
                  <SelectItem value="bottom">
                    {t('aiSettings.cropBottom')}
                  </SelectItem>
                  <SelectItem value="top_bottom">
                    {t('aiSettings.cropTopBottom')}
                  </SelectItem>
                </SelectContent>
              </Select>
              <p className="text-xs text-zinc-500">
                <Trans i18nKey="aiSettings.cropHint" components={{ code: <code /> }} />
              </p>
            </div>

            {/* Python OCR : 3ᵉ source d'extraction texte, deterministic. */}
            <PythonOCRPicker
              enabled={local.pythonOcrEnabled}
              engine={local.pythonOcrEngine}
              onToggle={(v) => setLocal({ ...local, pythonOcrEnabled: v })}
              onEngineChange={(e) => setLocal({ ...local, pythonOcrEngine: e })}
            />

            {/* Skip vision quand Python OCR est suffisant — économie
                de 30-120 s par zone. Slider 0 (jamais)…80 (agressif). */}
            <div className="grid gap-2">
              <div className="flex items-center justify-between">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.skipVision')}
                </label>
                <span className="text-xs font-mono text-purple-300">
                  {local.visionSkipIfPyocrGe === 0
                    ? t('aiSettings.never')
                    : t('aiSettings.chars', { count: local.visionSkipIfPyocrGe })}
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={80}
                step={5}
                value={local.visionSkipIfPyocrGe}
                onChange={(e) =>
                  setLocal({
                    ...local,
                    visionSkipIfPyocrGe: Number(e.target.value),
                  })
                }
                className="w-full h-1.5 accent-purple-500 bg-zinc-800 rounded-full"
              />
              <p className="text-xs text-zinc-500">
                {t('aiSettings.skipVisionHint')}
              </p>
            </div>

            {/* Sauver les crops PNG pour visualisation dans History. */}
            <div className="flex items-start justify-between gap-4 rounded border border-zinc-800 p-3">
              <div className="grid gap-1 flex-1">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.saveCrops')}
                </label>
                <p className="text-xs text-zinc-500">
                  <Trans
                    i18nKey="aiSettings.saveCropsHint"
                    components={{ code: <code className="text-zinc-400" /> }}
                  />
                </p>
              </div>
              <Switch
                checked={local.saveRunCrops}
                onCheckedChange={(v) =>
                  setLocal({ ...local, saveRunCrops: v === true })
                }
              />
            </div>

            <PromptField
              label={t('aiSettings.textPrompt')}
              value={local.textPrompt}
              onChange={(v) => setLocal({ ...local, textPrompt: v })}
            />
            <PromptField
              label={t('aiSettings.visionPrompt')}
              value={local.visionPrompt}
              onChange={(v) => setLocal({ ...local, visionPrompt: v })}
            />
            <PromptField
              label={t('aiSettings.arbiterPrompt')}
              value={local.arbiterPrompt}
              onChange={(v) => setLocal({ ...local, arbiterPrompt: v })}
              rows={7}
            />
          </CardContent>
        </Card>

        {/* --- Recherche automatique (pipeline wanted + IA ranker fusionnés) --- */}
        <Card className="bg-zinc-950 border-zinc-800">
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="text-zinc-100">
                {t('aiSettings.autoSearch')}
              </CardTitle>
              <Switch
                checked={local.wantedSearchEnabled}
                onCheckedChange={(v) =>
                  setLocal({ ...local, wantedSearchEnabled: v === true })
                }
              />
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-xs text-zinc-500 -mt-2">
              <Trans i18nKey="aiSettings.autoSearchHint" components={{ em: <em /> }} />
            </p>

            <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3 flex items-start gap-2">
              <Info className="size-4 text-blue-400 shrink-0 mt-0.5" />
              <p className="text-xs text-zinc-400">
                <Trans i18nKey="aiSettings.manualSearchHint" components={{ strong: <strong /> }} />
              </p>
            </div>

            <div className="flex items-center justify-between border-t border-zinc-800 pt-4">
              <div className="flex-1 pr-3">
                <label className="text-sm font-medium text-zinc-300 block">
                  {t('aiSettings.autoGrab')}
                </label>
                <p className="text-xs text-zinc-500 mt-0.5">
                  <Trans
                    i18nKey="aiSettings.autoGrabHint"
                    components={{ warn: <strong className="text-amber-400" />, em: <em /> }}
                  />
                </p>
              </div>
              <Switch
                checked={local.wantedSearchAutoGrabEnabled}
                onCheckedChange={(v) =>
                  setLocal({ ...local, wantedSearchAutoGrabEnabled: v === true })
                }
              />
            </div>

            <div className="grid gap-1.5">
              <label className="text-sm font-medium text-zinc-300">
                {t('aiSettings.autoGrabThreshold')}
              </label>
              <Input
                type="number"
                step="1"
                min={0}
                max={100}
                value={local.wantedSearchAutoGrabThreshold}
                onChange={(e) =>
                  setLocal({
                    ...local,
                    wantedSearchAutoGrabThreshold: Number(e.target.value),
                  })
                }
                disabled={!local.wantedSearchAutoGrabEnabled}
                className="bg-zinc-900 border-zinc-700 text-zinc-100"
              />
              <p className="text-xs text-zinc-500">
                {t('aiSettings.autoGrabThresholdHint')}
              </p>
            </div>

            <div className="grid gap-1.5">
              <label className="text-sm font-medium text-zinc-300">
                {t('aiSettings.minTitleMatch')}
              </label>
              <Input
                type="number"
                step="1"
                min={0}
                max={100}
                value={local.wantedSearchMinTitleMatch}
                onChange={(e) =>
                  setLocal({
                    ...local,
                    wantedSearchMinTitleMatch: Number(e.target.value),
                  })
                }
                disabled={!local.wantedSearchAutoGrabEnabled}
                className="bg-zinc-900 border-zinc-700 text-zinc-100"
              />
              <p className="text-xs text-zinc-500">
                {t('aiSettings.minTitleMatchHint')}
              </p>
            </div>

            <div className="grid gap-1.5">
              <label className="text-sm font-medium text-zinc-300">
                {t('aiSettings.minPythonScore')}
              </label>
              <Input
                type="number"
                step="1"
                min={0}
                max={100}
                value={local.wantedSearchMinPythonScore}
                onChange={(e) =>
                  setLocal({
                    ...local,
                    wantedSearchMinPythonScore: Number(e.target.value),
                  })
                }
                disabled={!local.wantedSearchAutoGrabEnabled}
                className="bg-zinc-900 border-zinc-700 text-zinc-100"
              />
              <p className="text-xs text-zinc-500">
                <Trans i18nKey="aiSettings.minPythonScoreHint" components={{ em: <em /> }} />
              </p>
            </div>

            <div className="grid gap-1.5">
              <label className="text-sm font-medium text-zinc-300">
                {t('editionLanguage.preferred')}
              </label>
              <Select
                value={local.wantedSearchEditionLanguage || 'any'}
                onValueChange={(v) =>
                  setLocal({ ...local, wantedSearchEditionLanguage: v === 'any' ? '' : v })
                }
              >
                <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="any">{t('editionLanguage.any')}</SelectItem>
                  {EDITION_LANGUAGES.map((code) => (
                    <SelectItem key={code} value={code}>
                      {languageName(code, i18n.language)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-zinc-500">{t('editionLanguage.preferredHint')}</p>
            </div>

            <div className="border-t border-zinc-800 pt-4 space-y-4">
              <div className="text-xs uppercase tracking-wide text-zinc-500">
                {t('aiSettings.cadence')}
              </div>

              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.interval')}
                </label>
                <Input
                  type="number"
                  step="1"
                  min={1}
                  max={10080}
                  value={local.wantedSearchIntervalMinutes}
                  onChange={(e) =>
                    setLocal({
                      ...local,
                      wantedSearchIntervalMinutes: Number(e.target.value),
                    })
                  }
                  disabled={!local.wantedSearchEnabled}
                  className="bg-zinc-900 border-zinc-700 text-zinc-100"
                />
                <p className="text-xs text-zinc-500">
                  <Trans i18nKey="aiSettings.intervalHint" components={{ strong: <strong /> }} />
                </p>
              </div>

              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.cooldown')}
                </label>
                <Input
                  type="number"
                  step="1"
                  min={0}
                  max={720}
                  value={local.wantedSearchCooldownHours}
                  onChange={(e) =>
                    setLocal({
                      ...local,
                      wantedSearchCooldownHours: Number(e.target.value),
                    })
                  }
                  disabled={!local.wantedSearchEnabled}
                  className="bg-zinc-900 border-zinc-700 text-zinc-100"
                />
                <p className="text-xs text-zinc-500">
                  <Trans i18nKey="aiSettings.cooldownHint" components={{ code: <code /> }} />
                </p>
              </div>

              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.maxPerCycle')}
                </label>
                <Input
                  type="number"
                  step="1"
                  min={1}
                  max={500}
                  value={local.wantedSearchMaxPerCycle}
                  onChange={(e) =>
                    setLocal({
                      ...local,
                      wantedSearchMaxPerCycle: Number(e.target.value),
                    })
                  }
                  disabled={!local.wantedSearchEnabled}
                  className="bg-zinc-900 border-zinc-700 text-zinc-100"
                />
                <p className="text-xs text-zinc-500">
                  {t('aiSettings.maxPerCycleHint')}
                </p>
              </div>
            </div>

            <div className="border-t border-zinc-800 pt-4 space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex-1 pr-3">
                  <div className="text-xs uppercase tracking-wide text-zinc-500">
                    {t('aiSettings.rankerTitle')}
                  </div>
                  <p className="text-xs text-zinc-500 mt-1">
                    {t('aiSettings.rankerHint')}
                  </p>
                </div>
                <Switch
                  checked={local.rankerEnabled}
                  onCheckedChange={(v) =>
                    setLocal({ ...local, rankerEnabled: v === true })
                  }
                />
              </div>

              <div className="rounded border border-zinc-800 bg-zinc-900/40 p-3 flex items-start gap-2">
                <Info className="size-4 text-blue-400 shrink-0 mt-0.5" />
                <p className="text-xs text-zinc-400">
                  <Trans i18nKey="aiSettings.rankerAdvice" components={{ strong: <strong /> }} />
                </p>
              </div>

              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.rankerAuthority')}
                </label>
                <Select
                  value={local.rankerMode}
                  onValueChange={(v: 'ai_wins' | 'ai_veto_only' | 'ai_advisory') =>
                    setLocal({ ...local, rankerMode: v })
                  }
                >
                  <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100" disabled={!local.rankerEnabled}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="ai_advisory">
                      {t('aiSettings.rankerAdvisory')}
                    </SelectItem>
                    <SelectItem value="ai_veto_only">
                      {t('aiSettings.rankerVeto')}
                    </SelectItem>
                    <SelectItem value="ai_wins">
                      {t('aiSettings.rankerWins')}
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <div className="grid sm:grid-cols-3 gap-4">
                <div className="grid gap-1.5">
                  <label className="text-sm font-medium text-zinc-300">
                    {t('aiSettings.batchSize')}
                  </label>
                  <Input
                    type="number"
                    min={2}
                    max={20}
                    value={local.rankerBatchSize}
                    onChange={(e) =>
                      setLocal({ ...local, rankerBatchSize: Number(e.target.value) })
                    }
                    disabled={!local.rankerEnabled}
                    className="bg-zinc-900 border-zinc-700 text-zinc-100"
                  />
                </div>
                <div className="grid gap-1.5">
                  <label className="text-sm font-medium text-zinc-300">
                    {t('aiSettings.topK')}
                  </label>
                  <Input
                    type="number"
                    min={1}
                    max={100}
                    value={local.rankerTopK}
                    onChange={(e) =>
                      setLocal({ ...local, rankerTopK: Number(e.target.value) })
                    }
                    disabled={!local.rankerEnabled}
                    className="bg-zinc-900 border-zinc-700 text-zinc-100"
                  />
                </div>
                <div className="grid gap-1.5">
                  <label className="text-sm font-medium text-zinc-300">
                    {t('aiSettings.confidence')}
                  </label>
                  <Input
                    type="number"
                    step="0.05"
                    min={0}
                    max={1}
                    value={local.rankerConfidenceThreshold}
                    onChange={(e) =>
                      setLocal({
                        ...local,
                        rankerConfidenceThreshold: Number(e.target.value),
                      })
                    }
                    disabled={!local.rankerEnabled}
                    className="bg-zinc-900 border-zinc-700 text-zinc-100"
                  />
                </div>
              </div>

              <PromptField
                label={t('aiSettings.rankerPrompt')}
                value={local.rankerPrompt}
                onChange={(v) => setLocal({ ...local, rankerPrompt: v })}
                rows={7}
              />
            </div>

            <div className="border-t border-zinc-800 pt-4 space-y-2">
              <div className="text-xs uppercase tracking-wide text-zinc-500">
                {t('aiSettings.queryTemplates')}
              </div>
              <div className="grid gap-1.5">
                <label className="text-sm font-medium text-zinc-300">
                  {t('aiSettings.queryFormats')}
                </label>
                <textarea
                  rows={12}
                  value={local.wantedSearchQueryTemplates.join('\n')}
                  onChange={(e) =>
                    setLocal({
                      ...local,
                      wantedSearchQueryTemplates: e.target.value
                        .split('\n')
                        .map((l) => l.trim())
                        .filter(Boolean),
                    })
                  }
                  disabled={!local.wantedSearchEnabled}
                  className="w-full rounded bg-zinc-900 border border-zinc-700 text-zinc-100 font-mono text-xs p-2 focus:border-purple-500 focus:outline-none"
                  spellCheck={false}
                />
                <p className="text-xs text-zinc-500">
                  <Trans
                    i18nKey="aiSettings.templatesHint"
                    components={{ strong: <strong />, code: <code /> }}
                  />
                </p>
                <p className="text-xs text-zinc-500">
                  <strong>{t('aiSettings.placeholders')}</strong>: <code>{'{title}'}</code>{' '}
                  <code>{'{number}'}</code>{' '}
                  <code>{'{year}'}</code>{' '}
                  <code>{'{month}'}</code>{' '}
                  <code>{'{day}'}</code>{' '}
                  <code>{'{month_pad}'}</code> (08){' '}
                  <code>{'{day_pad}'}</code> (02){' '}
                  <code>{'{month_fr}'}</code> (août){' '}
                  <code>{'{month_en}'}</code> (august)
                </p>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

/** Prompt editor with consistent styling — textarea that matches
 *  the app's input aesthetic. Isolated so I can tune it once. */
function PromptField({
  label,
  value,
  onChange,
  rows = 5,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  rows?: number
}) {
  return (
    <div className="grid gap-1.5">
      <label className="text-sm font-medium text-zinc-300">{label}</label>
      <textarea
        rows={rows}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-md border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-1 focus:ring-zinc-500 font-mono"
      />
    </div>
  )
}

/** Model picker : always a Select when the Ollama probe returned
 *  models. When the current value isn't in the list (e.g. user typed
 *  a model that's not yet pulled), show it as a hint and offer an
 *  "Autre…" option that reveals a raw text input.
 *
 *  When the probe hasn't returned yet (or 0 models), fall back to a
 *  raw input so the user isn't locked out. */
function ModelSelect({
  value,
  onChange,
  models,
  placeholder,
}: {
  value: string
  onChange: (v: string) => void
  models: string[]
  placeholder: string
}) {
  const { t } = useTranslation()
  const CUSTOM = '__custom__'
  const inList = models.includes(value)
  const [showCustom, setShowCustom] = useState(false)

  if (models.length === 0) {
    return (
      <div className="grid gap-1">
        <Input
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className="bg-zinc-900 border-zinc-700 text-zinc-100"
        />
        <p className="text-xs text-zinc-500">
          {t('aiSettings.noModel')}
        </p>
      </div>
    )
  }

  if (showCustom || (!inList && value !== '')) {
    return (
      <div className="grid gap-1">
        <Input
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className="bg-zinc-900 border-zinc-700 text-zinc-100"
        />
        <div className="flex items-center gap-2 text-xs">
          {!inList && (
            <span className="text-amber-400">
              {t('aiSettings.modelNotListed')}
            </span>
          )}
          <button
            type="button"
            className="text-zinc-400 hover:text-zinc-200 underline"
            onClick={() => {
              setShowCustom(false)
              if (!inList && models.length > 0) onChange(models[0])
            }}
          >
            {t('aiSettings.backToList')}
          </button>
        </div>
      </div>
    )
  }

  return (
    <Select
      value={value}
      onValueChange={(v) => {
        if (v === CUSTOM) {
          setShowCustom(true)
          return
        }
        onChange(v)
      }}
    >
      <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100">
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {models.map((m) => (
          <SelectItem key={m} value={m}>
            {m}
          </SelectItem>
        ))}
        <SelectItem value={CUSTOM}>{t('aiSettings.otherModel')}</SelectItem>
      </SelectContent>
    </Select>
  )
}


/** Variant de ``ModelSelect`` acceptant ``null`` pour représenter
 *  « pas d'override — fallback sur le modèle par défaut ». Radix
 *  Select refuse les value="" donc on utilise le sentinel ``DEFAULT``. */
function OverrideModelSelect({
  value,
  onChange,
  models,
  fallback,
}: {
  value: string | null
  onChange: (v: string | null) => void
  models: string[]
  fallback: string
}) {
  const { t } = useTranslation()
  const DEFAULT = '__default__'
  const current = value ?? DEFAULT
  return (
    <Select
      value={current}
      onValueChange={(v) => onChange(v === DEFAULT ? null : v)}
    >
      <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={DEFAULT}>
          {t('aiSettings.defaultOption', { model: fallback || t('aiSettings.none') })}
        </SelectItem>
        {models.map((m) => (
          <SelectItem key={m} value={m}>
            {m}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}


// ---- Python OCR (Tesseract / RapidOCR / EasyOCR) ------------------

const ENGINE_LABELS: Record<'tesseract' | 'rapidocr' | 'easyocr', string> = {
  tesseract: 'Tesseract',
  rapidocr: 'RapidOCR (ONNX)',
  easyocr: 'EasyOCR (PyTorch)',
}

function PythonOCRPicker({
  enabled,
  engine,
  onToggle,
  onEngineChange,
}: {
  enabled: boolean
  engine: 'tesseract' | 'rapidocr' | 'easyocr'
  onToggle: (v: boolean) => void
  onEngineChange: (e: 'tesseract' | 'rapidocr' | 'easyocr') => void
}) {
  const { t } = useTranslation()
  const probeQ = useQuery({
    queryKey: ['pyocr-probe'],
    queryFn: probePythonOCREngines,
    // Cache 5 min — install status ne bouge pas en runtime.
    staleTime: 5 * 60_000,
  })

  return (
    <div className="rounded border border-zinc-800 bg-zinc-900/30 p-3 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-sm text-zinc-100">
            {t('aiSettings.ocrTitle')}
          </div>
          <div className="text-xs text-zinc-500">
            {t('aiSettings.ocrHint')}
          </div>
        </div>
        <Switch
          checked={enabled}
          onCheckedChange={(v) => onToggle(v === true)}
        />
      </div>

      {enabled && (
        <div className="grid gap-1.5">
          <label className="text-xs font-medium text-zinc-400">
            {t('aiSettings.engine')}
          </label>
          <Select
            value={engine}
            onValueChange={(v: 'tesseract' | 'rapidocr' | 'easyocr') =>
              onEngineChange(v)
            }
          >
            <SelectTrigger className="bg-zinc-900 border-zinc-700 text-zinc-100">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(['tesseract', 'rapidocr', 'easyocr'] as const).map((key) => {
                const probe = probeQ.data?.find((p) => p.engine === key)
                const avail = probe?.available ?? true
                return (
                  <SelectItem key={key} value={key} disabled={!avail}>
                    {ENGINE_LABELS[key]}
                    {!avail && ` — ${t('aiSettings.unavailable')}`}
                  </SelectItem>
                )
              })}
            </SelectContent>
          </Select>
          <p className="text-xs text-zinc-500">
            {t(`aiSettings.engineHint.${engine}`)}
          </p>
          {probeQ.data && (
            <div className="mt-1 flex flex-wrap gap-1">
              {probeQ.data.map((p: PythonOCRProbeEntry) => (
                <span
                  key={p.engine}
                  className={
                    'inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] ' +
                    (p.available
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                      : 'border-red-500/30 bg-red-500/10 text-red-300')
                  }
                  title={p.error ?? ''}
                >
                  {ENGINE_LABELS[p.engine]} · {p.available ? 'ok' : 'ko'}
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
