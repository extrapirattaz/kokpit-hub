// Settings -> Features, under Sessions: "Code mode" (the terminal). Turning it on asks for the password again (a terminal runs
// any command on the server); off closes every terminal.
import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, Input, Switch, toast } from '@/components/ui'
import { SettingRow } from '@/features/common'
import { errorMessage, isApiError } from '@/lib/api'
import { qk } from '@/lib/queries/keys'
import { useSettings } from '@/lib/queries'
import { useT } from '@/i18n'
import { termApi, termKey } from './api'

/** The password, asked again; `onDone` once the terminal is on. */
export function EnableTerminal({ onClose, onDone }: { onClose: () => void; onDone?: () => void }) {
  const t = useT()
  const qc = useQueryClient()
  const [pw, setPw] = React.useState('')
  const [err, setErr] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const enable = async () => {
    setBusy(true)
    setErr('')
    try {
      await termApi.enable(pw)
      void qc.invalidateQueries({ queryKey: qk.settings })
      void qc.invalidateQueries({ queryKey: termKey })
      onClose()
      onDone?.()
    } catch (e) {
      setErr(isApiError(e, 'bad_password') ? t('term.badPassword') : errorMessage(e))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-sm">
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void enable()
          }}
          className="grid gap-4"
        >
          <DialogHeader>
            <DialogTitle>{t('term.enableTitle')}</DialogTitle>
            <DialogDescription>{t('term.enableDesc')}</DialogDescription>
          </DialogHeader>
          <Input type="password" autoFocus autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} placeholder={t('term.password')} aria-invalid={!!err} />
          {err && <p className="text-xs text-destructive">{err}</p>}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              {t('common.cancel')}
            </Button>
            <Button type="submit" loading={busy} disabled={!pw}>
              {t('term.enable')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function TerminalSetting({ on }: { on: boolean }) {
  const t = useT()
  const qc = useQueryClient()
  const [asking, setAsking] = React.useState(false)
  // an account of a Hub: decided by its organization (asked before the password, not after)
  const { data: s } = useSettings()
  const locked = !!s?.managed && 'code_mode' in s.managed.locked
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: qk.settings })
    void qc.invalidateQueries({ queryKey: termKey })
  }
  return (
    <>
      <SettingRow label={t('term.setting')} description={t('term.settingDesc')} htmlFor="ft-terminal">
        <span className="flex shrink-0 items-center gap-2">
          {locked && <span className="text-xs text-muted-foreground">{t('features.managed')}</span>}
          <Switch
            id="ft-terminal"
            checked={on}
            disabled={locked}
            onCheckedChange={(v) => {
              if (v) return setAsking(true)
              termApi.disable().then(refresh, (e) => toast.error(errorMessage(e)))
            }}
          />
        </span>
      </SettingRow>
      {asking && <EnableTerminal onClose={() => setAsking(false)} />}
    </>
  )
}
