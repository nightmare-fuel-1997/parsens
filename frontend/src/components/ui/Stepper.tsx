import { faNum } from '../../lib/format';
import { Icon } from './Icon';

export interface StepItem {
  id: string;
  title: string;
  subtitle?: string;
}

interface StepperProps {
  steps: StepItem[];
  /** Zero-based index of the currently active step. */
  current: number;
  orientation?: 'horizontal' | 'vertical' | 'responsive';
  className?: string;
}

/** Multi-step progress indicator (3-step login, 6-step provisioning flow). */
export function Stepper({ steps, current, orientation = 'responsive', className }: StepperProps) {
  return (
    <ol
      className={['ps-stepper', `ps-stepper--${orientation}`, className ?? ''].filter(Boolean).join(' ')}
      aria-label="مراحل انجام کار"
    >
      {steps.map((step, i) => {
        const state = i < current ? 'done' : i === current ? 'current' : 'pending';
        return (
          <li
            key={step.id}
            className={`ps-step ps-step--${state}`}
            aria-current={state === 'current' ? 'step' : undefined}
          >
            <div className="ps-step__head">
              <span className="ps-step__dot" aria-hidden="true">
                {state === 'done' ? <Icon name="check" size="sm" /> : faNum(i + 1)}
              </span>
              {i < steps.length - 1 ? <span className="ps-step__line" aria-hidden="true" /> : null}
            </div>
            <div className="ps-step__body">
              <div className="ps-step__title">{step.title}</div>
              {step.subtitle ? <div className="ps-step__sub">{step.subtitle}</div> : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
