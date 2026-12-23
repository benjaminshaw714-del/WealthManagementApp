import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { PrivacyModeProvider } from './context/PrivacyModeProvider'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <PrivacyModeProvider>
      <App />
    </PrivacyModeProvider>
  </StrictMode>,
)
