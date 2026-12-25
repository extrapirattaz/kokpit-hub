// Settings sub-navigation (route /settings/:section). Lightweight on purpose: also used by the palette.
// Sections are grouped under headings in the left column (and in the phone tabs, in the same order).
// Old ids keep working: SECTION_MOVED sends them to the section that took their content.
import { UserRound, Cpu, Waypoints, Globe, Bell, FileInput, History, Info, ToggleRight, Brain, Clock, DatabaseBackup, KeyRound, Mic, MonitorSmartphone, Paintbrush, Palette, Plug, Rss, Server, Shield, SlidersHorizontal, Sparkles, Trash2, type LucideIcon } from 'lucide-react'
import type { TKey } from '@/i18n'

export type SettingsSectionId =
  | 'general' | 'appearance' | 'profile' | 'security' | 'features'
  | 'engine' | 'memory' | 'kno' | 'skills' | 'mcp' | 'keys' | 'browser' | 'devices' | 'usage'
  | 'crons' | 'alerts' | 'feed' | 'voice'
  | 'themes'
  | 'import' | 'backup' | 'trash'
  | 'system' | 'updates' | 'about'

type SettingsGroupId = 'general' | 'ai' | 'automate' | 'notify' | 'workspace' | 'server'

export const SETTINGS_GROUPS: { id: SettingsGroupId; label: TKey }[] = [
  { id: 'general', label: 'settings.group.general' },
  { id: 'ai', label: 'settings.group.ai' },
  { id: 'automate', label: 'settings.group.automate' },
  { id: 'notify', label: 'settings.group.notify' },
  { id: 'workspace', label: 'settings.group.workspace' },
  { id: 'server', label: 'settings.group.server' },
]

export const SETTINGS_SECTIONS: { id: SettingsSectionId; group: SettingsGroupId; label: TKey; description: TKey; icon: LucideIcon; keywords?: string }[] = [
  { id: 'general', group: 'general', label: 'settings.general', description: 'settings.general.desc', icon: SlidersHorizontal, keywords: 'language timezone region install app phone home screen' },
  { id: 'appearance', group: 'general', label: 'settings.appearance', description: 'settings.appearance.desc', icon: Palette, keywords: 'theme dark light accent color background tint density compact font mono layout touch phone first screen look' },
  { id: 'profile', group: 'general', label: 'settings.profile', description: 'settings.profile.desc', icon: UserRound, keywords: 'pseudo name nickname avatar color emoji identity stay in touch contact news email register counter' },
  { id: 'security', group: 'general', label: 'settings.security', description: 'settings.security.desc', icon: Shield, keywords: 'password sign out 2fa two factor presentation privacy blur hide permission mode sandbox ask secrets protect' },
  { id: 'features', group: 'general', label: 'settings.features', description: 'settings.features.desc', icon: ToggleRight, keywords: 'features pages options agents tasks team mail email infra git devices tabs maxxing result line cost enable' },
  { id: 'voice', group: 'general', label: 'settings.voice', description: 'settings.voice.desc', icon: Mic, keywords: 'microphone speech transcription whisper dictation audio' },
  { id: 'engine', group: 'ai', label: 'settings.engine', description: 'settings.engine.desc', icon: Cpu, keywords: 'engine engines claude claude code opencode codex model models favourites favorites small model switch token sign in coding agent cli moteur moteurs' },
  { id: 'memory', group: 'ai', label: 'settings.memory', description: 'settings.memory.desc', icon: Brain, keywords: 'second brain memory.md clean compaction lines context compact idle smart resume' },
  { id: 'kno', group: 'ai', label: 'kok.kno.title', description: 'kok.kno.desc', icon: Waypoints, keywords: 'kno memory vault shared notes knowledge agents mcp memoire coffre' },
  { id: 'skills', group: 'ai', label: 'settings.skills', description: 'settings.skills.desc', icon: Sparkles, keywords: 'skills skill.md recipes commands slash abilities' },
  { id: 'mcp', group: 'ai', label: 'settings.mcp', description: 'settings.mcp.desc', icon: Plug, keywords: 'mcp servers tools connectors oauth model context protocol' },
  { id: 'keys', group: 'ai', label: 'settings.keys', description: 'settings.keys.desc', icon: KeyRound, keywords: 'secrets vault env api keys' },
  { id: 'browser', group: 'ai', label: 'nav.browser', description: 'browser.settingsDesc', icon: Globe, keywords: 'browser chromium harness browser web pages sign in login captcha profiles connections proxy tailscale phone exit navigateur' },
  { id: 'devices', group: 'ai', label: 'nav.devices', description: 'devices.settingsDesc', icon: MonitorSmartphone, keywords: 'devices computer phone android mac windows linux harness link computer use screen remote control take over appareils' },
  { id: 'crons', group: 'automate', label: 'nav.crons', description: 'crons.description', icon: Clock, keywords: 'cron jobs schedule scheduled tasks timer recurring once history run' },
  { id: 'alerts', group: 'notify', label: 'settings.alerts', description: 'settings.alerts.desc', icon: Bell, keywords: 'notifications alert sound badge pulse finished done browser phone push mobile team' },
  { id: 'feed', group: 'notify', label: 'settings.feed', description: 'settings.feed.desc', icon: Rss, keywords: 'notifications feed sources rules telegram silent loud muted server health problems stripe shopify github' },
  { id: 'themes', group: 'general', label: 'settings.themes', description: 'settings.themes.desc', icon: Paintbrush, keywords: 'themes theme colors look skin installed community css' },
  { id: 'import', group: 'workspace', label: 'settings.import', description: 'settings.import.desc', icon: FileInput, keywords: 'import migrate skills mcp codex hermes openclaw claude code zip memory data restore agent' },
  { id: 'backup', group: 'workspace', label: 'settings.backup', description: 'settings.backup.desc', icon: DatabaseBackup, keywords: 'github memory restore' },
  { id: 'trash', group: 'workspace', label: 'settings.trash', description: 'settings.trash.desc', icon: Trash2, keywords: 'deleted restore recycle bin undo corbeille' },
  { id: 'system', group: 'server', label: 'settings.system', description: 'settings.system.desc', icon: Server, keywords: 'health services logs cpu ram disk public address url files root' },
  { id: 'updates', group: 'server', label: 'settings.updates', description: 'settings.updates.desc', icon: History, keywords: 'update upgrade version check automatic changelog what is new release notes history' },
  { id: 'about', group: 'server', label: 'settings.about', description: 'about.desc', icon: Info, keywords: 'about license licence enterprise company key business fair source docs github community support donate donation sponsor bitcoin lightning' },
]

/** Sections that moved (old links, bookmarks, notifications): old id -> where its content is now. */
export const SECTION_MOVED: Record<string, string> = {
  // Kokpit Hub is 100 % local: no cloud providers nor Claude plan usage to show
  providers: '/settings/engine',
  usage: '/local-models?tab=usage',
  stats: '/local-models?tab=usage',
  claude: '/settings/engine?engine=claude-code',
  engines: '/settings/engine',
  license: '/settings/about',
  support: '/settings/about',
  docs: '/docs',
  packs: '/sessions',
  projects: '/sessions',
  templates: '/sessions',
  extensions: '/settings/themes',
  widgets: '/',
  pages: '/settings',
  views: '/settings',
  community: '/settings',
  telegram: '/connectors?tab=messaging&app=telegram',
  messaging: '/connectors?tab=messaging',
  webhooks: '/settings',
  events: '/settings',
  notifications: '/settings/alerts',
}
