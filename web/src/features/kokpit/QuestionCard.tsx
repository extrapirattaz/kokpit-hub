// A question of the "ideas" helper (server kokpit_chat.question): choices to press, the recommended one first, and an
// "i" that explains the question and its words. A free answer is typed as any message.
import * as React from 'react'
import { Info } from 'lucide-react'
import { useT } from '@/i18n'
import { Badge, Button, Card } from '@/components/ui'
import { Markdown } from '@/components/ui/markdown'
import type { Question } from './projectRules'

/** `onAnswer` missing: already answered. */
export function QuestionCard({ q, onAnswer }: { q: Question; onAnswer?: (text: string) => void }) {
  const t = useT()
  const [open, setOpen] = React.useState(false)
  const id = React.useId()
  return (
    <Card className="grid gap-3 p-4" data-testid="question-card">
      <div className="flex items-start gap-2">
        <p className="min-w-0 flex-1 text-[15px] font-medium">{q.question}</p>
        {q.why && (
          <Button size="icon-sm" variant={open ? 'secondary' : 'ghost'} aria-label={t('kok.question.why')} title={t('kok.question.why')} aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
            <Info />
          </Button>
        )}
      </div>
      {open && (
        <div id={id} className="grid gap-2 rounded-lg bg-muted p-3 text-sm">
          <Markdown>{q.why}</Markdown>
          {onAnswer && (
            <Button size="sm" variant="outline" className="justify-self-start" onClick={() => onAnswer(t('kok.question.moreAsk'))}>
              {t('kok.question.more')}
            </Button>
          )}
        </div>
      )}
      {q.options.length > 0 && (
        <div className="grid gap-1.5">
          {q.options.map((o, i) => (
            <Button key={o} variant="outline" disabled={!onAnswer} className="h-auto min-h-9 justify-start py-2 text-left whitespace-normal" onClick={() => onAnswer?.(o)}>
              <span className="min-w-0 flex-1">{o}</span>
              {i === 0 && q.options.length > 1 && <Badge variant="muted">{t('kok.question.best')}</Badge>}
            </Button>
          ))}
        </div>
      )}
      {onAnswer && <p className="text-xs text-muted-foreground">{t('kok.question.free')}</p>}
    </Card>
  )
}
