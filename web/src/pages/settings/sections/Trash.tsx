import { File, Folder, FolderKanban, History, MessageSquare, RotateCcw, Trash2 } from 'lucide-react'
import { useSaveSettings, useSettings, useTrash, useTrashDelete, useTrashEmpty, useTrashRestore } from '@/lib/queries'
import { useLang, useT } from '@/i18n'
import type { TrashItem, TrashKind } from '@/lib/types'
import { fmtBytes, fmtRelative } from '@/lib/format'
import { Badge, Button, DropdownMenuItem, EmptyState, Select, Sensitive, Skeleton, Tooltip, confirm, toast, useContextMenu, useMask } from '@/components/ui'
import { SettingRow } from '@/features/common'
import { SettingsCard, SectionStack } from './ui'

const ICON: Record<TrashKind, typeof File> = {
  file: File, folder: Folder, topic: FolderKanban, project: FolderKanban, session: MessageSquare, previous_versions: History,
}

function Row({ it }: { it: TrashItem }) {
  const t = useT()
  const lang = useLang()
  const mask = useMask()
  const restore = useTrashRestore()
  const del = useTrashDelete()
  const Icon = ICON[it.kind] || File
  const restoreIt = async () => {
    try {
      const r = await restore.mutateAsync(it.id)
      // The row is removed by invalidation; this notification must survive its unmount.
      toast.success(t('trash.restored', { path: mask(r.restored_to || t('trash.root'), 10) }))
    } catch { /* useMut already reports the error. */ }
  }
  const deleteIt = async () => {
    if (await confirm({ title: t('trash.deleteConfirm', { name: mask(it.name, 8) }), description: t('trash.deleteDesc'), destructive: true, confirmText: t('trash.deleteForever') }))
      del.mutate(it.id)
  }
  // Right click (long press): the row's two buttons as a menu.
  const ctx = useContextMenu()
  return (
    <li {...ctx.props} className="flex items-center gap-3 px-4 py-3">
      <Icon className="size-4 shrink-0 text-muted-foreground" />
      <div className="grid min-w-0 flex-1 gap-0.5">
        <span className="flex min-w-0 items-center gap-2 text-sm font-medium">
          <span className="truncate">
            <Sensitive>{it.name}</Sensitive>
          </span>
          <Badge variant="muted" className="shrink-0">{t(`trash.kind.${it.kind}`)}</Badge>
        </span>
        <span className="truncate text-xs text-muted-foreground">
          {fmtRelative(it.at, lang)} · {fmtBytes(it.size)}
          {it.kind !== 'session' && it.sessions > 0 && ` · ${t('trash.sessions', { count: it.sessions })}`}
          {it.original && (
            <>
              {' · '}
              <Sensitive>{it.original || t('trash.root')}</Sensitive>
            </>
          )}
        </span>
      </div>
      {it.restorable && (
        <Button
          variant="outline"
          size="sm"
          aria-label={t('trash.restore')}
          loading={restore.isPending}
          onClick={restoreIt}
        >
          <RotateCcw /> <span className="max-md:sr-only">{t('trash.restore')}</span>
        </Button>
      )}
      <Tooltip content={t('trash.deleteForever')}>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={t('trash.deleteForever')}
          loading={del.isPending}
          onClick={deleteIt}
        >
          <Trash2 />
        </Button>
      </Tooltip>
      {ctx.menu(
        <>
          {it.restorable && (
            <DropdownMenuItem onSelect={restoreIt}>
              <RotateCcw /> {t('trash.restore')}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem destructive onSelect={deleteIt}>
            <Trash2 /> {t('trash.deleteForever')}
          </DropdownMenuItem>
        </>,
      )}
    </li>
  )
}

/** A delay the owner picks: the usual ones, the one saved by hand if it is another, then never (0). */
function KeepDays({ setting, usual, label }: { setting: 'archive_keep_days' | 'box_keep_days'; usual: number[]; label: string }) {
  const t = useT()
  const { data: settings } = useSettings()
  const save = useSaveSettings()
  const v = settings?.[setting] ?? usual[0]
  const days = [...new Set([...usual, v, 0])].sort((a, b) => (a || 1e9) - (b || 1e9))
  return (
    <SettingRow label={label}>
      <Select
        value={String(v)}
        onValueChange={(x) => save.mutate({ [setting]: Number(x) })}
        options={days.map((d) => ({ value: String(d), label: d ? t('trash.archiveDays', { count: d }) : t('trash.archiveNever') }))}
        aria-label={label}
        className="w-40"
        disabled={!settings}
        data-testid={setting.replaceAll('_', '-')}
      />
    </SettingRow>
  )
}

/** Settings `archive_keep_days`: archived sessions older than this go to the trash on the nightly pass (0 = never). */
function ArchiveCard({ keepDays }: { keepDays: number }) {
  const t = useT()
  return (
    <SettingsCard title={t('trash.archiveTitle')} description={t('trash.archiveDesc', { days: keepDays })}>
      <KeepDays setting="archive_keep_days" usual={[30, 60, 90, 180, 365]} label={t('trash.archiveAfter')} />
    </SettingsCard>
  )
}

/** Settings `box_keep_days`: the files of a sandbox left without a message go on the nightly pass (0 = never). */
function BoxCard() {
  const t = useT()
  return (
    <SettingsCard title={t('trash.boxTitle')} description={t('trash.boxDesc')}>
      <KeepDays setting="box_keep_days" usual={[7, 14, 30, 90]} label={t('trash.boxAfter')} />
    </SettingsCard>
  )
}

export function TrashSection() {
  const t = useT()
  const { data, isLoading, isError, refetch } = useTrash()
  const empty = useTrashEmpty()
  const items = data?.items || []
  return (
    <SectionStack>
      <SettingsCard
        title={
          <span className="flex items-center gap-2">
            {t('trash.title')} {!isError && <Badge variant="muted">{items.length}</Badge>}
          </span>
        }
        description={t('trash.desc', { days: data?.keep_days ?? 30 })}
        actions={
          !isError && items.length > 0 && (
            <Button
              variant="outline"
              size="sm"
              loading={empty.isPending}
              onClick={async () => {
                if (await confirm({ title: t('trash.emptyConfirm'), description: t('trash.deleteDesc'), destructive: true, confirmText: t('trash.empty') }))
                  empty.mutate(undefined, { onSuccess: () => toast.success(t('trash.emptied')) })
              }}
            >
              <Trash2 /> {t('trash.empty')}
            </Button>
          )
        }
        className="[&>div:last-child]:p-0 [&>div:last-child]:pt-4"
      >
        {isLoading ? (
          <div className="grid gap-2 p-4">
            <Skeleton className="h-12" />
            <Skeleton className="h-12" />
          </div>
        ) : isError ? (
          <EmptyState compact tone="error" icon={Trash2} title={t('trash.loadFailed')} description={t('trash.loadFailedDesc')} action={<Button variant="outline" size="sm" onClick={() => void refetch()}>{t('common.retry')}</Button>} />
        ) : !items.length ? (
          <EmptyState compact icon={Trash2} title={t('trash.none')} description={t('trash.noneDesc')} />
        ) : (
          <ul className="divide-y border-t">
            {items.map((it) => (
              <Row key={it.id} it={it} />
            ))}
          </ul>
        )}
      </SettingsCard>
      <ArchiveCard keepDays={data?.keep_days ?? 30} />
      <BoxCard />
    </SectionStack>
  )
}
