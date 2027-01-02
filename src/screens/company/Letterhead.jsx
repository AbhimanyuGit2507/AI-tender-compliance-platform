import { useMemo, useRef, useState } from 'react';
import { ImageUp, Wand2, X } from 'lucide-react';
import { Button, ErrorState, Field, Notice, SkeletonList, useToast } from '../../ui';
import { useLetterhead, useSaveLetterhead, useUploadLetterheadImage } from '../../data/company';
import { ForEditors } from '../shared/ForEditors';
import { useServerForm, useUnsavedWarning } from './shared';

const MAX_MB = 5;

function toForm(c = {}) {
  return {
    enabled: c.enabled !== false,
    apply_mode: c.apply_mode || 'all_except_stamp',
    header_mode: c.header_mode === 'image' && c.header_image_data_url ? 'image' : 'text',
    header_text: c.header_text || '',
    header_subtext: c.header_subtext || '',
    header_image_data_url: c.header_image_data_url || null,
    footer_mode: c.footer_mode === 'image' && c.footer_image_data_url ? 'image' : 'text',
    footer_text: c.footer_text || '',
    footer_image_data_url: c.footer_image_data_url || null,
  };
}

function ModeSwitch({ legend, name, value, onChange }) {
  return (
    <fieldset className="co-yesno">
      <legend className="field-label">{legend}</legend>
      <div className="row">
        {[['text', 'Type text'], ['image', 'Use an image']].map(([v, label]) => (
          <label key={v} className="chip-toggle">
            <input type="radio" name={name} value={v} checked={value === v} onChange={() => onChange(v)} />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function ImagePicker({ position, url, busy, onPick, onRemove }) {
  const label = position === 'header' ? 'header' : 'footer';
  return (
    <div className="stack-sm">
      {url ? (
        <div className="co-lh-thumb">
          <img src={url} alt={`Current ${label} image`} />
        </div>
      ) : (
        <p className="xsmall faint">No {label} image yet.</p>
      )}
      <div className="row">
        <Button size="sm" icon={ImageUp} loading={busy} onClick={onPick}>
          {url ? `Replace ${label} image` : `Upload ${label} image`}
        </Button>
        {url && <Button size="sm" variant="ghost" icon={X} onClick={onRemove}>Remove image</Button>}
      </div>
      <span className="xsmall faint">PNG, JPG or the first page of a PDF, up to {MAX_MB} MB. A wide strip works best.</span>
    </div>
  );
}

function Preview({ f, companyName }) {
  const header = f.header_mode === 'image' && f.header_image_data_url
    ? <img src={f.header_image_data_url} alt="" />
    : (
      <div className="co-lh-text">
        <strong>{f.header_text || companyName || 'Your company name'}</strong>
        {f.header_subtext && <span>{f.header_subtext}</span>}
      </div>
    );
  const footer = f.footer_mode === 'image' && f.footer_image_data_url
    ? <img src={f.footer_image_data_url} alt="" />
    : <span>{f.footer_text || 'Footer text, like address, phone and GSTIN'}</span>;
  return (
    <figure className={`co-lh-page${f.enabled ? '' : ' co-lh-off'}`} aria-label="Letterhead preview">
      <div className="co-lh-head">{header}</div>
      <div className="co-lh-body" aria-hidden="true">
        <span className="co-lh-line co-lh-short" />
        <span className="co-lh-line" />
        <span className="co-lh-line" />
        <span className="co-lh-line co-lh-mid" />
        <span className="co-lh-line" />
        <span className="co-lh-line co-lh-short" />
      </div>
      <div className="co-lh-foot">{footer}</div>
      <figcaption className="xsmall faint">
        {f.enabled ? 'How the top and bottom of each generated form will look.' : 'Letterhead is off. Forms are generated on plain paper.'}
      </figcaption>
    </figure>
  );
}

/** The usual three lines, from what the company page already knows. */
export function fromCompany(v = {}) {
  return {
    header_text: v.company_name || '',
    header_subtext: v.location || '',
    footer_text: [v.gstin && `GSTIN ${v.gstin}`, v.office_phone, v.office_email].filter(Boolean).join(' · '),
  };
}

function LetterheadForm({ data, vault }) {
  const companyName = vault.company_name;
  const known = fromCompany(vault);
  const server = useMemo(() => toForm(data), [data]);
  const { form, setForm, dirty, reset } = useServerForm(server);
  const save = useSaveLetterhead();
  const uploadImg = useUploadLetterheadImage();
  const { toast } = useToast();
  const input = useRef(null);
  const pos = useRef('header');
  const [error, setError] = useState(null);
  useUnsavedWarning(dirty);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const setMode = (k) => (v) => setForm((f) => ({ ...f, [k]: v }));

  const pick = (position) => {
    pos.current = position;
    setError(null);
    input.current?.click();
  };

  const onFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const position = pos.current;
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(`“${file.name}” is larger than ${MAX_MB} MB. Use a smaller image.`);
      return;
    }
    try {
      const res = await uploadImg.mutateAsync({ file, position });
      setForm((f) => ({ ...f, [`${position}_mode`]: 'image', [`${position}_image_data_url`]: res?.data_url || null }));
      toast('Uploaded');
    } catch (err) {
      setError(`The image wasn’t uploaded: ${err?.message || 'the server didn’t respond.'} Try again.`);
    }
  };

  const onSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    try {
      await save.mutateAsync({
        ...form,
        header_image_data_url: form.header_mode === 'image' ? form.header_image_data_url : null,
        footer_image_data_url: form.footer_mode === 'image' ? form.footer_image_data_url : null,
      });
      toast('Saved');
    } catch (err) {
      setError(`Your letterhead wasn’t saved: ${err?.message || 'the server didn’t respond.'} Try again.`);
    }
  };

  const busy = (p) => uploadImg.isPending && uploadImg.variables?.position === p;

  return (
    <form className="co-lh" onSubmit={onSubmit} noValidate>
      <input ref={input} type="file" accept=".png,.jpg,.jpeg,.webp,.pdf" className="visually-hidden" tabIndex={-1} aria-hidden="true" onChange={onFile} />
      <div className="stack"><ForEditors>
        <div className="panel">
          <div className="panel-body stack">
            <label className="check">
              <input type="checkbox" checked={form.enabled} onChange={(e) => setForm((f) => ({ ...f, enabled: e.target.checked }))} />
              Print my letterhead on generated forms
            </label>
            {!form.header_text && !form.header_subtext && !form.footer_text && known.header_text && (
              <div className="row">
                <Button size="sm" icon={Wand2} onClick={() => setForm((f) => ({ ...f, ...known }))}>Fill from my company details</Button>
              </div>
            )}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>Header</h2></div>
          <div className="panel-body stack">
            <ModeSwitch legend="Header style" name="header_mode" value={form.header_mode} onChange={setMode('header_mode')} />
            {form.header_mode === 'text' ? (
              <>
                <Field label="Header line" hint="Usually your company name.">
                  {(p) => <input className="input" value={form.header_text} onChange={set('header_text')} placeholder={companyName || ''} {...p} />}
                </Field>
                <Field label="Second line" hint="Address, GSTIN or registration number.">
                  {(p) => <input className="input" value={form.header_subtext} onChange={set('header_subtext')} {...p} />}
                </Field>
              </>
            ) : (
              <ImagePicker
                position="header"
                url={form.header_image_data_url}
                busy={busy('header')}
                onPick={() => pick('header')}
                onRemove={() => setForm((f) => ({ ...f, header_mode: 'text', header_image_data_url: null }))}
              />
            )}
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2>Footer</h2></div>
          <div className="panel-body stack">
            <ModeSwitch legend="Footer style" name="footer_mode" value={form.footer_mode} onChange={setMode('footer_mode')} />
            {form.footer_mode === 'text' ? (
              <Field label="Footer text" hint="e.g. office address, phone and email.">
                {(p) => <textarea className="textarea" rows={2} value={form.footer_text} onChange={set('footer_text')} {...p} />}
              </Field>
            ) : (
              <ImagePicker
                position="footer"
                url={form.footer_image_data_url}
                busy={busy('footer')}
                onPick={() => pick('footer')}
                onRemove={() => setForm((f) => ({ ...f, footer_mode: 'text', footer_image_data_url: null }))}
              />
            )}
          </div>
        </div>

        {error && <Notice tone="fail">{error}</Notice>}

        <div className="co-savebar row">
          <Button type="submit" variant="primary" disabled={!dirty} loading={save.isPending}>Save letterhead</Button>
          {dirty && <Button variant="ghost" onClick={reset}>Discard changes</Button>}
          <span className="small faint">{dirty ? 'You have unsaved changes.' : 'All changes saved.'}</span>
        </div>
      </ForEditors></div>

      <div className="co-lh-side">
        <h2 className="visually-hidden">Preview</h2>
        <Preview f={form} companyName={companyName} />
      </div>
    </form>
  );
}

export default function Letterhead({ vault }) {
  const q = useLetterhead();
  if (q.isLoading) return <SkeletonList rows={3} />;
  if (q.isError) return <ErrorState title="Your letterhead didn’t load." error={q.error} onRetry={q.refetch} />;
  return <LetterheadForm data={q.data} vault={vault} />;
}
