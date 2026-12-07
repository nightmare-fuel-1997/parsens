import { useEffect, useRef, type KeyboardEvent } from 'react';
import { faNum, toLatinDigits } from '../../lib/format';

interface OtpInputProps {
  value: string;
  onChange(value: string): void;
  onComplete?(value: string): void;
  length?: number;
  disabled?: boolean;
  autoFocus?: boolean;
  label: string;
}

/** 6-cell code input. Accepts Persian digits, paste and SMS autofill (one-time-code). */
export function OtpInput({ value, onChange, onComplete, length = 6, disabled, autoFocus, label }: OtpInputProps) {
  const refs = useRef<(HTMLInputElement | null)[]>([]);
  const digits = Array.from({ length }, (_, i) => value[i] ?? '');

  useEffect(() => {
    if (autoFocus) refs.current[Math.min(value.length, length - 1)]?.focus();
    // focus only on mount / when re-enabled
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoFocus, disabled]);

  const commit = (next: string) => {
    const v = next.replace(/\D/g, '').slice(0, length);
    onChange(v);
    if (v.length === length) onComplete?.(v);
  };

  const handleChange = (i: number, raw: string) => {
    const typed = toLatinDigits(raw).replace(/\D/g, '');
    const arr = digits.slice();
    if (!typed) {
      arr[i] = '';
      commit(arr.join(''));
      return;
    }
    for (let k = 0; k < typed.length && i + k < length; k++) arr[i + k] = typed[k];
    commit(arr.join(''));
    refs.current[Math.min(i + typed.length, length - 1)]?.focus();
  };

  const handleKey = (i: number, e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Backspace' && !digits[i] && i > 0) {
      e.preventDefault();
      const arr = digits.slice();
      arr[i - 1] = '';
      commit(arr.join(''));
      refs.current[i - 1]?.focus();
    }
  };

  return (
    <div className="ps-otp" role="group" aria-label={label}>
      {digits.map((d, i) => (
        <input
          key={i}
          ref={(el) => {
            refs.current[i] = el;
          }}
          className="ps-otp__cell"
          value={d}
          inputMode="numeric"
          autoComplete={i === 0 ? 'one-time-code' : 'off'}
          disabled={disabled}
          aria-label={`رقم ${faNum(i + 1)} از ${faNum(length)}`}
          onChange={(e) => handleChange(i, e.target.value)}
          onKeyDown={(e) => handleKey(i, e)}
          onFocus={(e) => e.target.select()}
        />
      ))}
    </div>
  );
}
