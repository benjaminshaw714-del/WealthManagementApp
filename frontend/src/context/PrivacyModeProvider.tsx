import { useEffect, useState, type PropsWithChildren } from 'react'
import { PrivacyModeContext } from './PrivacyModeContext'

export function PrivacyModeProvider({ children }: PropsWithChildren) {
  const [privacyMode, setPrivacyMode] = useState(
    () => localStorage.getItem('privacyMode') === 'true',
  )

  useEffect(() => {
    localStorage.setItem('privacyMode', String(privacyMode))
  }, [privacyMode])

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (!event.shiftKey || event.key.toLowerCase() !== 'p' || event.altKey || event.ctrlKey || event.metaKey) {
        return
      }
      const target = event.target
      if (
        target instanceof Element
        && target.closest('input, textarea, select, [contenteditable="true"]')
      ) {
        return
      }
      event.preventDefault()
      setPrivacyMode((enabled) => !enabled)
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [])

  return (
    <PrivacyModeContext.Provider
      value={{ privacyMode, togglePrivacyMode: () => setPrivacyMode((enabled) => !enabled) }}
    >
      {children}
    </PrivacyModeContext.Provider>
  )
}
