import { useId } from 'react';
import { faNum } from '../../lib/format';
import { Icon } from '../ui/Icon';
import { ThemeToggle } from '../ui/ThemeToggle';

/** Geometric Persian Kashi tile pattern + telemetry wave SVG overlay styled strictly via theme variables. */
export function KashiBackdrop({ showWave = true }: { showWave?: boolean }) {
  const pid = useId().replace(/:/g, '');
  return (
    <svg className="lg-kashi" viewBox="0 0 660 820" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <defs>
        <pattern id={`kashi-${pid}`} width="110" height="110" patternUnits="userSpaceOnUse">
          <g fill="none" stroke="var(--auth-side-tile)" strokeWidth="1.2">
            <path d="M55 8 L67 43 L102 55 L67 67 L55 102 L43 67 L8 55 L43 43 Z" />
            <circle cx="55" cy="55" r="14" />
            <path d="M0 0 L22 22 M110 0 L88 22 M0 110 L22 88 M110 110 L88 88" />
          </g>
        </pattern>
        <linearGradient id={`wave-${pid}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="var(--auth-side-wave)" />
          <stop offset="1" stopColor="transparent" />
        </linearGradient>
      </defs>
      <rect width="660" height="820" fill={`url(#kashi-${pid})`} />
      {showWave ? (
        <>
          <path
            d="M0 560 C 80 548, 140 572, 220 556 S 360 530, 440 540 S 580 520, 660 500 L 660 820 L 0 820 Z"
            fill={`url(#wave-${pid})`}
          />
          <path
            d="M0 560 C 80 548, 140 572, 220 556 S 360 530, 440 540 S 580 520, 660 500"
            fill="none"
            stroke="var(--auth-side-wave-stroke)"
            strokeWidth="2"
          />
        </>
      ) : null}
    </svg>
  );
}

export interface AuthStepItem {
  label: string;
  shortLabel?: string;
}

export function AuthSteps({ steps, current }: { steps: AuthStepItem[]; current: number }) {
  return (
    <div className="lg-steps" aria-label="مراحل ورود">
      {steps.map((s, i) => {
        const done = i < current;
        const on = i === current;
        return (
          <div key={s.label} style={{ display: 'contents' }}>
            <span className={['lg-step', done ? 'is-done' : '', on ? 'is-on' : ''].filter(Boolean).join(' ')}>
              <span className="lg-step__n">{faNum(i + 1)}</span>
              {s.shortLabel ? (
                <>
                  <span className="lg-step__long">{s.label}</span>
                  <span className="visually-hidden">{s.label}</span>
                </>
              ) : (
                <span>{s.label}</span>
              )}
            </span>
            {i < steps.length - 1 ? <span className={['lg-step__line', done ? 'is-done' : ''].filter(Boolean).join(' ')} /> : null}
          </div>
        );
      })}
    </div>
  );
}

interface MobileHeroProps {
  subtitle: string;
  pillText: string;
}

export function AuthMobileHero({ subtitle, pillText }: MobileHeroProps) {
  return (
    <header className="lg-mhero">
      <KashiBackdrop showWave={false} />
      <div className="lg-mhero__row">
        <div className="lg-mhero__brand">
          <span className="lg-mhero__logo" aria-hidden="true">
            <Icon name="pulse" />
          </span>
          <div>
            <div className="lg-mhero__title">پارسنس</div>
            <div className="lg-mhero__sub">{subtitle}</div>
          </div>
        </div>
        <div className="lg-mhero__actions">
          <span className="lg-mhero__pill">
            <span className="lg-side__dot" aria-hidden="true" />
            <span>{pillText}</span>
          </span>
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
