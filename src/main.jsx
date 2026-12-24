import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './ui/ui.css';
import App from './App.jsx';
import { reloadOnStaleBuild } from './lib/staleBuild';

reloadOnStaleBuild();

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}
