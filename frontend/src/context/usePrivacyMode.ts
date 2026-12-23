import { useContext } from 'react'
import { PrivacyModeContext } from './PrivacyModeContext'

export function usePrivacyMode() {
  const context = useContext(PrivacyModeContext)
  if (context === null) {
    throw new Error('usePrivacyMode must be used within a PrivacyModeProvider.')
  }
  return context
}
