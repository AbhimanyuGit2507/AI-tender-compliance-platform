import { Field } from '../../ui';
import { tx } from '../../lib/i18n';
import { amountPreview } from './shared';

/** ₹ input that accepts "4.85 cr", "48.5 lakh" or "4,85,00,000" and previews it. */
export function MoneyField({ label, term, value, onChange, onBlur, error, hint, placeholder = tx('e.g. {example}', { example: '4.85 cr' }), required }) {
  const preview = amountPreview(value);
  return (
    <Field label={label} term={term} error={error} hint={preview ? `= ${preview}` : hint}>
      {(p) => (
        <input
          className="input num"
          inputMode="decimal"
          autoComplete="off"
          placeholder={placeholder}
          value={value}
          required={required}
          onChange={(e) => onChange(e.target.value)}
          onBlur={onBlur}
          {...p}
        />
      )}
    </Field>
  );
}
