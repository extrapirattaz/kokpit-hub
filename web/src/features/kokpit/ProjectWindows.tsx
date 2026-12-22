// The windows of Project mode, over any page: a new project, a new agent of a project, a project's folder and KNO link.
import { useWorkspace } from '@/lib/queries'
import { AgentMaker } from './AgentMaker'
import { useOpenProject } from './ModeBar'
import { LinkProjectDialog, NewProjectDialog } from './ProjectDialog'
import { useProjectMode } from './projectMode'

export function ProjectWindows() {
  const { asked, ask } = useProjectMode()
  const open = useOpenProject()
  const { data: ws } = useWorkspace()
  const project = ws?.projects.find((p) => p.name === asked?.project)
  const close = () => ask(null)
  if (asked?.what === 'project')
    return (
      <NewProjectDialog
        onClose={close}
        onCreated={(path) => {
          const name = path.split('/')[1]
          void open(name, `/project/${encodeURIComponent(name)}`)
        }}
      />
    )
  if (asked?.what === 'settings' && project) return <LinkProjectDialog project={project} onClose={close} />
  return <AgentMaker open={asked?.what === 'agent'} onOpenChange={(o) => !o && close()} project={asked?.project} />
}
