import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, BookOpen, Calendar, Clock, Copy, Check } from 'lucide-react';
import { EmptyState, ErrorState, SkeletonList } from '../../ui';
import api from '../../services/api';
import { useTitle } from '../../lib/useTitle';
import PublicLayout from './PublicLayout';

function formatBlogDate(iso) {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });
  } catch {
    return '';
  }
}

/** Safe React renderer for lightweight Markdown (headings, bullet lists, callouts, paragraphs). Zero HTML injection. */
export function BlogContent({ content }) {
  const blocks = [];
  const lines = String(content || '').replace(/\r\n/g, '\n').split('\n');
  let listItems = [];
  let paraLines = [];

  const flushPara = () => {
    if (paraLines.length) {
      blocks.push({ type: 'p', text: paraLines.join(' ') });
      paraLines = [];
    }
  };
  const flushList = () => {
    if (listItems.length) {
      blocks.push({ type: 'ul', items: listItems });
      listItems = [];
    }
  };

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      flushPara();
      flushList();
      continue;
    }
    if (line.startsWith('### ')) {
      flushPara();
      flushList();
      blocks.push({ type: 'h3', text: line.slice(4) });
    } else if (line.startsWith('## ')) {
      flushPara();
      flushList();
      blocks.push({ type: 'h2', text: line.slice(3) });
    } else if (line.startsWith('# ')) {
      flushPara();
      flushList();
      blocks.push({ type: 'h2', text: line.slice(2) });
    } else if (line.startsWith('- ') || line.startsWith('* ')) {
      flushPara();
      listItems.push(line.slice(2));
    } else if (line.startsWith('> ')) {
      flushPara();
      flushList();
      blocks.push({ type: 'quote', text: line.slice(2) });
    } else {
      flushList();
      paraLines.push(line);
    }
  }
  flushPara();
  flushList();

  return (
    <div className="pub-blog-body">
      {blocks.map((b, i) => {
        if (b.type === 'h2') return <h2 key={i}>{b.text}</h2>;
        if (b.type === 'h3') return <h3 key={i}>{b.text}</h3>;
        if (b.type === 'quote') return <blockquote key={i}>{b.text}</blockquote>;
        if (b.type === 'ul') return <ul key={i}>{b.items.map((item, j) => <li key={j}>{item}</li>)}</ul>;
        return <p key={i}>{b.text}</p>;
      })}
    </div>
  );
}

export function Blog() {
  useTitle('Blog');
  const [posts, setPosts] = useState([]);
  const [categories, setCategories] = useState([]);
  const [activeCategory, setActiveCategory] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = async (cat = activeCategory) => {
    try {
      setLoading(true);
      const res = await api.listBlogPosts({ category: cat, limit: 30 });
      setPosts(res?.posts || []);
      if (Array.isArray(res?.categories)) setCategories(res.categories);
      setError(null);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(activeCategory);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeCategory]);

  return (
    <PublicLayout>
      <div className="pub-wrap pub-page">
        <header className="pub-page-head">
          <h1>Blog</h1>
          <p className="pub-lead">
            Practical guides on government tender eligibility, documentation checklists, GeM and CPPP rules, and winning bids.
          </p>
        </header>

        {/* "All" is there from the start, so the articles do not move down when the other topics arrive. */}
        {(loading || categories.length > 0) && (
          <div className="pub-blog-cats" role="tablist" aria-label="Filter by category">
            <button
              type="button"
              role="tab"
              aria-selected={activeCategory === ''}
              className={`pub-blog-chip${activeCategory === '' ? ' is-active' : ''}`}
              onClick={() => setActiveCategory('')}
            >
              All
            </button>
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                role="tab"
                aria-selected={activeCategory === cat}
                className={`pub-blog-chip${activeCategory === cat ? ' is-active' : ''}`}
                onClick={() => setActiveCategory(cat)}
              >
                {cat}
              </button>
            ))}
          </div>
        )}

        <section className={`pub-block${loading ? ' pub-blog-loading' : ''}`} aria-label="Published articles">
          {loading ? (
            <SkeletonList rows={3} h={160} />
          ) : error ? (
            <ErrorState title="Blog articles didn’t load." error={error} onRetry={() => load(activeCategory)} />
          ) : !posts.length ? (
            <EmptyState
              icon={BookOpen}
              title="No articles published yet."
              actions={<Link to="/try" className="btn btn-primary">Read a tender free</Link>}
            >
              New tender guides and compliance updates will appear here soon.
            </EmptyState>
          ) : (
            <ul className="pub-blog-grid">
              {posts.map((post) => (
                <li key={post.id} className="panel pub-blog-card">
                  {post.cover_image_url && (
                    <Link to={`/blog/${post.slug}`} className="pub-blog-cover-link">
                      <img src={post.cover_image_url} alt="" className="pub-blog-cover" loading="lazy" />
                    </Link>
                  )}
                  <div className="pub-blog-card-body">
                    <div className="pub-blog-meta xsmall muted">
                      <span className="pub-blog-cat">{post.category}</span>
                      {post.published_at && (
                        <span><Calendar size={12} aria-hidden="true" /> {formatBlogDate(post.published_at)}</span>
                      )}
                      <span><Clock size={12} aria-hidden="true" /> {post.read_time_minutes || 3} min read</span>
                    </div>
                    <h2>
                      <Link to={`/blog/${post.slug}`}>{post.title}</Link>
                    </h2>
                    {post.excerpt && <p className="muted small">{post.excerpt}</p>}
                    <Link to={`/blog/${post.slug}`} className="pub-blog-read small">Read article</Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </PublicLayout>
  );
}

export function BlogPost() {
  const { slug } = useParams();
  const [post, setPost] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [copied, setCopied] = useState(false);

  useTitle(post?.title || 'Blog');

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        setLoading(true);
        const res = await api.getBlogPost(slug);
        if (active) {
          setPost(res);
          setError(null);
        }
      } catch (err) {
        if (active) setError(err);
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => { active = false; };
  }, [slug]);

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch { /* clipboard unavailable */ }
  };

  return (
    <PublicLayout>
      <div className="pub-wrap pub-page pub-narrow">
        <p className="pub-blog-back">
          <Link to="/blog"><ArrowLeft size={14} aria-hidden="true" /> Back to Blog</Link>
        </p>

        {loading ? (
          <div className="pub-blog-loading"><SkeletonList rows={5} h={40} /></div>
        ) : error ? (
          <ErrorState
            title={error?.status === 404 ? 'Article not found.' : 'This article didn’t load.'}
            error={error}
            actions={<Link to="/blog" className="btn btn-primary">See all articles</Link>}
          />
        ) : post ? (
          <article className="pub-blog-article">
            <header className="pub-page-head">
              <div className="pub-blog-meta small muted">
                <span className="pub-blog-cat">{post.category}</span>
                {post.published_at && (
                  <span><Calendar size={13} aria-hidden="true" /> {formatBlogDate(post.published_at)}</span>
                )}
                <span><Clock size={13} aria-hidden="true" /> {post.read_time_minutes || 3} min read</span>
              </div>
              <h1>{post.title}</h1>
              {post.excerpt && <p className="pub-lead">{post.excerpt}</p>}
              <div className="pub-blog-byline small muted">
                <span>By {post.author_name || 'BidBharo Team'}</span>
                <button type="button" className="btn btn-ghost btn-sm" onClick={copyLink}>
                  {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                  <span>{copied ? 'Link copied' : 'Copy link'}</span>
                </button>
              </div>
            </header>

            {post.cover_image_url && (
              <img src={post.cover_image_url} alt="" className="pub-blog-hero-img" />
            )}

            <BlogContent content={post.content} />

            <section className="pub-block pub-cta-row" aria-label="Try BidBharo">
              <p className="strong">Have a tender PDF ready? Read its summary, EMD, and key dates free.</p>
              <Link to="/try" className="btn btn-primary btn-lg">Read a tender free</Link>
            </section>
          </article>
        ) : null}
      </div>
    </PublicLayout>
  );
}

export default Blog;

