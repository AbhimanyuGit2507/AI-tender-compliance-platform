import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { useTitle } from '../../lib/useTitle';
import PublicLayout from './PublicLayout';

export default function NotFound() {
  useTitle('Page not found');
  const { isAuthenticated } = useAuth();
  return (
    <PublicLayout>
      <div className="pub-wrap pub-page pub-narrow pub-404">
        <p className="pub-404-code" aria-hidden="true">404</p>
        <h1>This page doesn’t exist.</h1>
        <p className="muted">The link may be old or mistyped.</p>
        <div className="row">
          {isAuthenticated
            ? <Link to="/today" className="btn btn-primary">Go to Today</Link>
            : <Link to="/" className="btn btn-primary">Go to home</Link>}
        </div>
      </div>
    </PublicLayout>
  );
}
