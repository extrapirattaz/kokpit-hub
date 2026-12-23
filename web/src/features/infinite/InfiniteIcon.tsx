// A sphere holding the infinity sign, a padlock over it.
import * as React from 'react'

export function InfiniteIcon({ className }: { className?: string }) {
  const id = React.useId()
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <defs>
        <radialGradient id={`${id}s`} cx="0.35" cy="0.3" r="0.8">
          <stop offset="0" stopColor="currentColor" stopOpacity="0" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0.32" />
        </radialGradient>
        <mask id={`${id}m`} maskUnits="userSpaceOnUse" x="0" y="0" width="24" height="24">
          <rect width="24" height="24" fill="#fff" stroke="none" />
          <path d="M13 24v-8.2a5 5 0 0 1 10-1.5V24z" fill="#000" stroke="none" />
        </mask>
      </defs>
      <g mask={`url(#${id}m)`}>
        <circle cx="10.8" cy="10.8" r="9.6" fill={`url(#${id}s)`} />
        <path d="M10.8 10.6C9.4 8.7 8.4 8 7.2 8a2.6 2.6 0 0 0 0 5.2c1.2 0 2.2-.7 3.6-2.6S13.2 8 14.4 8a2.6 2.6 0 0 1 0 5.2c-1.2 0-2.2-.7-3.6-2.6Z" />
      </g>
      <rect x="14.6" y="17.2" width="8" height="5.8" rx="1.3" fill="currentColor" stroke="none" />
      <path d="M16.4 17v-1.3a2.2 2.2 0 0 1 4.4 0V17" />
    </svg>
  )
}
