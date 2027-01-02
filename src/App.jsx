import { Component, Suspense, lazy } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation, useParams } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from './context/ThemeContext';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ToastProvider, Button, ErrorState } from './ui';
import ServerWakingBanner from './components/common/ServerWakingBanner';
import { AppShell } from './app/AppShell';
import { AppLanguage } from './app/AppLanguage';
import { FreshCache } from './app/FreshCache';
import { SITE } from './lib/site';
import { tx } from './lib/i18n';

const Landing = lazy(() => import('./screens/public/Landing'));
const Pricing = lazy(() => import('./screens/public/Pricing'));
const Explore = lazy(() => import('./screens/public/Explore'));
const ExploreTender = lazy(() => import('./screens/public/ExploreTender'));
const Blog = lazy(() => import('./screens/public/Blog').then((m) => ({ default: m.Blog })));
const BlogPost = lazy(() => import('./screens/public/Blog').then((m) => ({ default: m.BlogPost })));
const Try = lazy(() => import('./screens/public/Try'));
const SignIn = lazy(() => import('./screens/public/SignIn'));
const Legal = lazy(() => import('./screens/public/Legal'));
const NotFound = lazy(() => import('./screens/public/NotFound'));

const Today = lazy(() => import('./screens/Today'));
const Find = lazy(() => import('./screens/Find'));
const TenderListing = lazy(() => import('./screens/find/TenderListing'));
const Tenders = lazy(() => import('./screens/Tenders'));
const TenderPage = lazy(() => import('./screens/tender/TenderPage'));
const Company = lazy(() => import('./screens/Company'));
const Billing = lazy(() => import('./screens/Billing'));
const Instruments = lazy(() => import('./screens/Instruments'));
const MarketIntel = lazy(() => import('./screens/MarketIntel'));
const Desk = lazy(() => import('./screens/Desk'));
const AcceptInvite = lazy(() => import('./screens/AcceptInvite'));
const Settings = lazy(() => import('./screens/Settings'));
const Alerts = lazy(() => import('./screens/Alerts'));
const Admin = lazy(() => import('./pages/Admin').then((m) => ({ default: m.Admin })));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (count, err) => (err?.status && err.status < 500 ? false : count < 2),
      refetchOnWindowFocus: false,
    },
  },
});

class RouteBoundary extends Component {
  state = { error: null };

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('Page error:', error, info);
  }

  render() {
    if (!this.state.error) return this.props.children;
    const chunkFailed = /dynamically imported module|Loading chunk/i.test(this.state.error.message || '');
    return (
      <div className="page page-narrow">
        <div className="empty" role="alert">
          <h3>{chunkFailed ? 'A new version of BidBharo is available.' : 'Something went wrong on this page.'}</h3>
          <p>{chunkFailed ? 'Reload to get it.' : `Reload the page. If it happens again, tell us at ${SITE.supportEmail}.`}</p>
          <Button variant="primary" onClick={() => window.location.reload()}>Reload page</Button>
        </div>
      </div>
    );
  }
}

function PageLoading() {
  return (
    <div className="page" aria-busy="true">
      <div className="skeleton" style={{ height: 32, width: 240, marginBottom: 24 }} />
      <div className="skeleton" style={{ height: 160 }} />
    </div>
  );
}

function Boundary({ children }) {
  const { pathname } = useLocation();
  return (
    <RouteBoundary key={pathname}>
      <Suspense fallback={<PageLoading />}>{children}</Suspense>
    </RouteBoundary>
  );
}

export function RequireAuth({ children }) {
  const { isAuthenticated, isLoading, unreachable, refreshUser } = useAuth();
  const location = useLocation();
  if (isLoading) return <PageLoading />;
  if (unreachable) {
    return (
      <div className="page page-narrow">
        <ErrorState title={tx('We can’t reach the server.')} error={{ message: tx('You are still signed in. We keep trying by ourselves.') }} onRetry={refreshUser} />
      </div>
    );
  }
  if (!isAuthenticated) {
    const next = encodeURIComponent(location.pathname + location.search);
    let expired = '';
    try {
      if (sessionStorage.getItem('bidbharo_session_expired')) {
        sessionStorage.removeItem('bidbharo_session_expired');
        expired = '&expired=1';
      }
    } catch { /* storage blocked */ }
    return <Navigate to={`/login?next=${next}${expired}`} replace />;
  }
  return children;
}

function RequireGuest({ children }) {
  const { isAuthenticated, isLoading } = useAuth();
  const { search } = useLocation();
  if (isLoading) return <PageLoading />;
  if (!isAuthenticated) return children;
  const next = new URLSearchParams(search).get('next');
  const safe = next && next.startsWith('/') && !next.startsWith('//') ? next : '/today';
  return <Navigate to={safe} replace />;
}

function LegacyWorkspace() {
  const { tenderId } = useParams();
  return <Navigate to={tenderId ? `/tenders/${tenderId}/overview` : '/tenders'} replace />;
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <AuthProvider>
          <FreshCache />
          <ToastProvider>
            <ServerWakingBanner />
            <BrowserRouter>
              <RouteBoundary>
                <Suspense fallback={<PageLoading />}>
                <AppLanguage>
                <Routes>
                  {/* Public */}
                  <Route path="/" element={<Landing />} />
                  <Route path="/explore" element={<Explore />} />
                  <Route path="/explore/:irn" element={<ExploreTender />} />
                  <Route path="/pricing" element={<Pricing />} />
                  <Route path="/try" element={<Try />} />
                  <Route path="/login" element={<RequireGuest><SignIn mode="login" /></RequireGuest>} />
                  <Route path="/signup" element={<RequireGuest><SignIn mode="signup" /></RequireGuest>} />
                  <Route path="/register" element={<Navigate to="/signup" replace />} />
                  <Route path="/privacy" element={<Legal page="privacy" />} />
                  <Route path="/terms" element={<Legal page="terms" />} />
                  <Route path="/refunds" element={<Legal page="refunds" />} />
                  <Route path="/contact" element={<Legal page="contact" />} />
                  <Route path="/privacy-policy" element={<Navigate to="/privacy" replace />} />
                  <Route path="/terms-and-conditions" element={<Navigate to="/terms" replace />} />
                  <Route path="/solutions" element={<Navigate to="/#how-it-works" replace />} />
                  <Route path="/blog" element={<Blog />} />
                  <Route path="/blog/:slug" element={<BlogPost />} />
                  <Route path="/faq" element={<Navigate to="/#faq" replace />} />

                  {/* App */}
                  <Route element={<RequireAuth><AppShell /></RequireAuth>}>
                    <Route path="/today" element={<Boundary><Today /></Boundary>} />
                    <Route path="/find" element={<Boundary><Find /></Boundary>} />
                    <Route path="/find/:irn" element={<Boundary><TenderListing /></Boundary>} />
                    <Route path="/tenders" element={<Boundary><Tenders /></Boundary>} />
                    <Route path="/tenders/:id" element={<Navigate to="overview" replace />} />
                    <Route path="/tenders/:id/:tab" element={<Boundary><TenderPage /></Boundary>} />
                    <Route path="/company" element={<Navigate to="/company/details" replace />} />
                    <Route path="/company/:section" element={<Boundary><Company /></Boundary>} />
                    <Route path="/instruments" element={<Boundary><Instruments /></Boundary>} />
                    <Route path="/alerts" element={<Boundary><Alerts /></Boundary>} />
                    <Route path="/intel" element={<Boundary><MarketIntel /></Boundary>} />
                    <Route path="/desk" element={<Boundary><Desk /></Boundary>} />
                    <Route path="/invite" element={<Boundary><AcceptInvite /></Boundary>} />
                    <Route path="/billing" element={<Boundary><Billing /></Boundary>} />
                    <Route path="/settings" element={<Boundary><Settings /></Boundary>} />
                    <Route path="/admin/*" element={<Boundary><Admin /></Boundary>} />

                    {/* Legacy paths */}
                    <Route path="/app" element={<Navigate to="/today" replace />} />
                    <Route path="/workspace" element={<LegacyWorkspace />} />
                    <Route path="/workspace/:tenderId" element={<LegacyWorkspace />} />
                    <Route path="/dashboard" element={<Navigate to="/tenders" replace />} />
                    <Route path="/discovery" element={<Navigate to="/find" replace />} />
                    <Route path="/vault" element={<Navigate to="/company/details" replace />} />
                    <Route path="/profile" element={<Navigate to="/company/details" replace />} />
                    <Route path="/plans" element={<Navigate to="/billing" replace />} />
                  </Route>

                  <Route path="*" element={<NotFound />} />
                </Routes>
                </AppLanguage>
                </Suspense>
              </RouteBoundary>
            </BrowserRouter>
          </ToastProvider>
        </AuthProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}
