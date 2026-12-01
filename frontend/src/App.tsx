import { BrowserRouter } from 'react-router-dom';
import { ThemeProvider } from '@/hooks/useTheme';
import { AuthProvider } from '@/hooks/useAuth';
import { ToastProvider } from '@/hooks/useToast';
import { AiSettingsProvider } from '@/hooks/useAiSettings';
import { ToastContainer } from '@/components/feature/ToastContainer';
import { AppRoutes } from '@/router';
import { contractUiEnabled } from '@/features/contracts/featureFlags';

export default function App() {
  if (contractUiEnabled && window.location.pathname.startsWith('/contract-invitation/')) {
    // The invitation is verified by its own contract-scoped API session.
    return <BrowserRouter basename={__BASE_PATH__}><AppRoutes /></BrowserRouter>;
  }
  if (import.meta.env.DEV && import.meta.env.VITE_CONTRACT_PREVIEW === '1' &&
      (window.location.pathname === '/contract-preview' || window.location.pathname === '/contract-admin-preview')) {
    // The fictional preview must not initialize auth, AI settings or backend reads.
    return <BrowserRouter basename={__BASE_PATH__}><AppRoutes /></BrowserRouter>;
  }
  return <ThemeProvider><BrowserRouter basename={__BASE_PATH__}>
    <ToastProvider><AiSettingsProvider><AuthProvider>
      <AppRoutes /><ToastContainer />
    </AuthProvider></AiSettingsProvider></ToastProvider>
  </BrowserRouter></ThemeProvider>;
}
