import React, { useCallback, useEffect, useState } from 'react';
import {
  Plus,
  Edit3,
  Trash2,
  ExternalLink,
  Search,
  Eye,
  X,
  Send,
  Save,
} from 'lucide-react';
import api from '../../services/api';
import { BlogContent } from '../../screens/public/Blog';

const EMPTY_FORM = {
  title: '',
  slug: '',
  category: 'Tender Guides',
  author_name: 'BidBharo Team',
  cover_image_url: '',
  excerpt: '',
  content: '',
  status: 'draft',
};

const CATEGORIES = [
  'Tender Guides',
  'Eligibility & Compliance',
  'GeM & CPPP',
  'MSME & EMD',
  'Product Updates',
];

function slugify(str) {
  return (str || '')
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 160);
}

function fmtDate(iso) {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
  } catch {
    return iso;
  }
}

export function AdminBlogsTab({ showToast }) {
  const [posts, setPosts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all'); // all | published | draft

  const [editorOpen, setEditorOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [slugTouched, setSlugTouched] = useState(false);
  const [previewMode, setPreviewMode] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState(null);

  const loadPosts = useCallback(async () => {
    try {
      setLoading(true);
      const res = await api.getAdminBlogPosts({
        status: statusFilter === 'all' ? '' : statusFilter,
        q: search.trim(),
      });
      setPosts(res?.posts || []);
      setError(null);
    } catch (err) {
      setError(err.message || 'Could not load blog posts');
    } finally {
      setLoading(false);
    }
  }, [statusFilter, search]);

  useEffect(() => {
    loadPosts();
  }, [loadPosts]);

  const openCreate = () => {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setSlugTouched(false);
    setPreviewMode(false);
    setEditorOpen(true);
  };

  const openEdit = (post) => {
    setEditingId(post.id);
    setForm({
      title: post.title || '',
      slug: post.slug || '',
      category: post.category || 'Tender Guides',
      author_name: post.author_name || 'BidBharo Team',
      cover_image_url: post.cover_image_url || '',
      excerpt: post.excerpt || '',
      content: post.content || '',
      status: post.status || 'draft',
    });
    setSlugTouched(true);
    setPreviewMode(false);
    setEditorOpen(true);
  };

  const handleTitleChange = (val) => {
    setForm((prev) => ({
      ...prev,
      title: val,
      slug: slugTouched ? prev.slug : slugify(val),
    }));
  };

  const handleSave = async (targetStatus) => {
    const nextStatus = targetStatus || form.status;
    if (!form.title.trim() || form.title.trim().length < 3) {
      showToast('Title must be at least 3 characters.', 'error');
      return;
    }
    if (!form.content.trim() || form.content.trim().length < 10) {
      showToast('Article content must be at least 10 characters.', 'error');
      return;
    }
    const payload = {
      title: form.title.trim(),
      slug: form.slug.trim() || undefined,
      category: form.category.trim() || 'Tender Guides',
      author_name: form.author_name.trim() || 'BidBharo Team',
      cover_image_url: form.cover_image_url.trim() || null,
      excerpt: form.excerpt.trim() || null,
      content: form.content.trim(),
      status: nextStatus,
    };
    try {
      setSaving(true);
      if (editingId) {
        await api.updateAdminBlogPost(editingId, payload);
        showToast(nextStatus === 'published' ? 'Blog post published' : 'Blog post saved');
      } else {
        await api.createAdminBlogPost(payload);
        showToast(nextStatus === 'published' ? 'Blog post published' : 'Draft created');
      }
      setEditorOpen(false);
      await loadPosts();
    } catch (err) {
      showToast(err.message || 'Could not save blog post', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleQuickToggleStatus = async (post) => {
    const nextStatus = post.status === 'published' ? 'draft' : 'published';
    try {
      await api.updateAdminBlogPost(post.id, { status: nextStatus });
      showToast(nextStatus === 'published' ? 'Post published live' : 'Moved back to drafts');
      await loadPosts();
    } catch (err) {
      showToast(err.message || 'Status update failed', 'error');
    }
  };

  const handleDelete = async (post) => {
    if (!window.confirm(`Delete "${post.title}"? This cannot be undone.`)) return;
    try {
      setDeletingId(post.id);
      await api.deleteAdminBlogPost(post.id);
      showToast('Blog post deleted');
      await loadPosts();
    } catch (err) {
      showToast(err.message || 'Could not delete post', 'error');
    } finally {
      setDeletingId(null);
    }
  };

  const inputStyle = {
    width: '100%',
    padding: '9px 12px',
    borderRadius: 8,
    border: '1px solid var(--border-subtle)',
    background: 'var(--bg-canvas)',
    color: 'var(--text-primary)',
    fontSize: 13.5,
    boxSizing: 'border-box',
  };

  const labelStyle = {
    display: 'block',
    fontSize: 12,
    fontWeight: 700,
    color: 'var(--text-secondary)',
    marginBottom: 5,
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* Header row */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h3 style={{ fontSize: 16, fontWeight: 800, marginBottom: 4 }}>Blog Posts</h3>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)', margin: 0 }}>
            Write, edit, and publish articles directly to the public <strong>/blog</strong> page and landing page.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <a
            href="/blog"
            target="_blank"
            rel="noopener noreferrer"
            className="btn btn-secondary"
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5, textDecoration: 'none' }}
          >
            <ExternalLink size={13} />
            <span>Open public blog</span>
          </a>
          <button
            type="button"
            onClick={openCreate}
            className="btn btn-primary"
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5 }}
          >
            <Plus size={14} />
            <span>New Blog Post</span>
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="surface-card" style={{ padding: 14, display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
        <div style={{ position: 'relative', flex: '1 1 240px' }}>
          <Search size={14} style={{ position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)', color: 'var(--text-tertiary)' }} />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by title, slug, or category..."
            style={{ ...inputStyle, paddingLeft: 32 }}
          />
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          {['all', 'published', 'draft'].map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setStatusFilter(s)}
              className={statusFilter === s ? 'btn btn-primary' : 'btn btn-secondary'}
              style={{ fontSize: 12, padding: '7px 12px', textTransform: 'capitalize' }}
            >
              {s}
            </button>
          ))}
        </div>
      </div>

      {/* Editor Modal / Inline Card */}
      {editorOpen && (
        <div className="surface-card" style={{ padding: 24, border: '1px solid var(--accent-primary)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16, flexWrap: 'wrap', gap: 10 }}>
            <h4 style={{ fontSize: 15, fontWeight: 800, margin: 0 }}>
              {editingId ? 'Edit Blog Post' : 'Create Blog Post'}
            </h4>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 6 }}
                onClick={() => setPreviewMode((p) => !p)}
              >
                <Eye size={13} />
                <span>{previewMode ? 'Back to Editor' : 'Preview'}</span>
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                aria-label="Close editor"
                onClick={() => setEditorOpen(false)}
              >
                <X size={16} />
              </button>
            </div>
          </div>

          {previewMode ? (
            <div style={{ background: '#fff', color: '#111827', borderRadius: 12, padding: 28, border: '1px solid #e5e7eb' }}>
              <div style={{ fontSize: 12, fontWeight: 700, color: '#013D8D', marginBottom: 6 }}>{form.category || 'Tender Guides'}</div>
              <h2 style={{ fontSize: 28, fontWeight: 800, margin: '0 0 8px' }}>{form.title || 'Untitled post'}</h2>
              {form.excerpt && <p style={{ fontSize: 15, color: '#4b5563', margin: '0 0 20px' }}>{form.excerpt}</p>}
              {form.cover_image_url && (
                <img src={form.cover_image_url} alt="" style={{ width: '100%', maxHeight: 320, objectFit: 'cover', borderRadius: 10, marginBottom: 20 }} />
              )}
              <BlogContent content={form.content || 'Start typing your article content...'} />
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 14 }}>
                <div>
                  <label htmlFor="blog-title" style={labelStyle}>Title *</label>
                  <input
                    id="blog-title"
                    type="text"
                    value={form.title}
                    onChange={(e) => handleTitleChange(e.target.value)}
                    placeholder="e.g. Complete Checklist for CPWD Tender Eligibility"
                    style={inputStyle}
                  />
                </div>
                <div>
                  <label htmlFor="blog-slug" style={labelStyle}>URL Slug</label>
                  <input
                    id="blog-slug"
                    type="text"
                    value={form.slug}
                    onChange={(e) => {
                      setSlugTouched(true);
                      setForm((prev) => ({ ...prev, slug: e.target.value }));
                    }}
                    placeholder="auto-generated-from-title"
                    style={{ ...inputStyle, fontFamily: 'var(--font-mono)', fontSize: 12.5 }}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 14 }}>
                <div>
                  <label htmlFor="blog-category" style={labelStyle}>Category</label>
                  <input
                    id="blog-category"
                    list="bidbharo-blog-categories"
                    value={form.category}
                    onChange={(e) => setForm((prev) => ({ ...prev, category: e.target.value }))}
                    style={inputStyle}
                  />
                  <datalist id="bidbharo-blog-categories">
                    {CATEGORIES.map((c) => <option key={c} value={c} />)}
                  </datalist>
                </div>
                <div>
                  <label htmlFor="blog-author" style={labelStyle}>Author</label>
                  <input
                    id="blog-author"
                    type="text"
                    value={form.author_name}
                    onChange={(e) => setForm((prev) => ({ ...prev, author_name: e.target.value }))}
                    style={inputStyle}
                  />
                </div>
                <div>
                  <label htmlFor="blog-cover" style={labelStyle}>Cover Image URL (optional)</label>
                  <input
                    id="blog-cover"
                    type="text"
                    value={form.cover_image_url}
                    onChange={(e) => setForm((prev) => ({ ...prev, cover_image_url: e.target.value }))}
                    placeholder="https://... or /landing/hero-1.webp"
                    style={inputStyle}
                  />
                </div>
              </div>

              <div>
                <label htmlFor="blog-excerpt" style={labelStyle}>Short Excerpt</label>
                <textarea
                  id="blog-excerpt"
                  rows={2}
                  value={form.excerpt}
                  onChange={(e) => setForm((prev) => ({ ...prev, excerpt: e.target.value }))}
                  placeholder="One or two sentences shown on the blog listing and landing page."
                  style={{ ...inputStyle, resize: 'vertical' }}
                />
              </div>

              <div>
                <label htmlFor="blog-content" style={labelStyle}>
                  Article Content * <span style={{ fontWeight: 400, color: 'var(--text-tertiary)' }}>(supports ## Headings, ### Subheadings, - Bullet lists, &gt; Callouts, and blank lines for paragraphs)</span>
                </label>
                <textarea
                  id="blog-content"
                  rows={12}
                  value={form.content}
                  onChange={(e) => setForm((prev) => ({ ...prev, content: e.target.value }))}
                  placeholder={'## Key takeaway\nWrite your paragraph here.\n\n- First checklist item\n- Second checklist item'}
                  style={{ ...inputStyle, fontFamily: 'var(--font-mono)', fontSize: 13, lineHeight: 1.6, resize: 'vertical' }}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, flexWrap: 'wrap', paddingTop: 6 }}>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setEditorOpen(false)}
                  disabled={saving}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={saving}
                  onClick={() => handleSave('draft')}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
                >
                  <Save size={14} />
                  <span>Save Draft</span>
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={saving}
                  onClick={() => handleSave('published')}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
                >
                  <Send size={14} />
                  <span>{editingId && form.status === 'published' ? 'Update Published' : 'Publish Live'}</span>
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* List */}
      <div className="surface-card" style={{ padding: 0, overflow: 'hidden' }}>
        {loading ? (
          <div style={{ padding: 24, fontSize: 13, color: 'var(--text-secondary)' }}>Loading blog posts...</div>
        ) : error ? (
          <div style={{ padding: 24, fontSize: 13, color: '#ef4444' }}>
            {error}{' '}
            <button type="button" className="btn btn-secondary" style={{ marginLeft: 8 }} onClick={loadPosts}>Retry</button>
          </div>
        ) : !posts.length ? (
          <div style={{ padding: 36, textAlign: 'center', color: 'var(--text-secondary)', fontSize: 13.5 }}>
            No blog posts yet. Click <strong>New Blog Post</strong> to publish your first article.
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
              <thead>
                <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)', fontSize: 12 }}>
                  <th style={{ padding: '12px 16px' }}>Title</th>
                  <th style={{ padding: '12px 12px' }}>Category</th>
                  <th style={{ padding: '12px 12px' }}>Status</th>
                  <th style={{ padding: '12px 12px' }}>Date</th>
                  <th style={{ padding: '12px 16px', textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {posts.map((post) => (
                  <tr key={post.id} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                    <td style={{ padding: '12px 16px', maxWidth: 340 }}>
                      <div style={{ fontWeight: 700, color: 'var(--text-primary)' }}>{post.title}</div>
                      <div style={{ fontSize: 11.5, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)' }}>/blog/{post.slug}</div>
                    </td>
                    <td style={{ padding: '12px 12px', color: 'var(--text-secondary)' }}>{post.category}</td>
                    <td style={{ padding: '12px 12px' }}>
                      <span
                        style={{
                          padding: '3px 9px',
                          borderRadius: 999,
                          fontSize: 11,
                          fontWeight: 700,
                          textTransform: 'uppercase',
                          background: post.status === 'published' ? 'rgba(16, 185, 129, 0.14)' : 'rgba(148, 163, 184, 0.18)',
                          color: post.status === 'published' ? '#10b981' : 'var(--text-secondary)',
                        }}
                      >
                        {post.status}
                      </span>
                    </td>
                    <td style={{ padding: '12px 12px', color: 'var(--text-secondary)', whiteSpace: 'nowrap' }}>
                      {fmtDate(post.published_at || post.updated_at)}
                    </td>
                    <td style={{ padding: '12px 16px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                      <div style={{ display: 'inline-flex', gap: 6 }}>
                        {post.status === 'published' && (
                          <a
                            href={`/blog/${post.slug}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="btn btn-ghost"
                            title="View live"
                            style={{ padding: '5px 8px' }}
                          >
                            <ExternalLink size={14} />
                          </a>
                        )}
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => handleQuickToggleStatus(post)}
                          style={{ padding: '5px 9px', fontSize: 11.5 }}
                        >
                          {post.status === 'published' ? 'Unpublish' : 'Publish'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => openEdit(post)}
                          aria-label={`Edit ${post.title}`}
                          style={{ padding: '5px 8px' }}
                        >
                          <Edit3 size={14} />
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          onClick={() => handleDelete(post)}
                          disabled={deletingId === post.id}
                          aria-label={`Delete ${post.title}`}
                          style={{ padding: '5px 8px', color: '#ef4444' }}
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

