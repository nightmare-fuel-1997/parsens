import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

// Self-hosted fonts (Arabic + Latin subsets only; no CDN dependency).
import '@fontsource/estedad/arabic-400.css';
import '@fontsource/estedad/latin-400.css';
import '@fontsource/estedad/arabic-600.css';
import '@fontsource/estedad/latin-600.css';
import '@fontsource/estedad/arabic-700.css';
import '@fontsource/estedad/latin-700.css';
import '@fontsource/vazirmatn/arabic-700.css';
import '@fontsource/vazirmatn/latin-700.css';
import '@fontsource/vazirmatn/arabic-800.css';
import '@fontsource/vazirmatn/latin-800.css';

import './styles/tokens.css';
import './styles/base.css';
import './styles/ui.css';
import './styles/shell.css';
import './styles/login.css';
import './styles/dashboard.css';
import './styles/slot-detail.css';
import './styles/alerts.css';
import './styles/groups.css';
import './styles/reports.css';
import './styles/members.css';
import './styles/install-audit.css';
import './styles/platform.css';
import './styles/tour.css';

import { App } from './App';
import { installDomMutationGuard } from './lib/domGuard';
import { installGlobalErrorHandlers } from './lib/errorReporter';

// Fake backend for running the UI without Django: `npm run dev:mock`.
if (import.meta.env.DEV && import.meta.env.MODE === 'mock') {
  await import('./mocks/mockFetch');
}

installDomMutationGuard();
installGlobalErrorHandlers();

const root = document.getElementById('root');
if (!root) throw new Error('#root not found');

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
