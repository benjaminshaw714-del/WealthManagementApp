import { createContext } from 'react'

export type PrivacyModeContextValue = {
  privacyMode: boolean
  togglePrivacyMode: () => void
}

export const PrivacyModeContext = createContext<PrivacyModeContextValue | null>(null)
