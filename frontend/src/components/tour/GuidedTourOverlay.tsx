import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { createPortal } from 'react-dom';
import { faNum } from '../../lib/format';
import { Button } from '../ui/Button';
import { Icon } from '../ui/Icon';
import { useTour } from './TourContext';
import type { TourPlacement } from './tourSteps';

interface RectBox {
  top: number;
  left: number;
  width: number;
  height: number;
}

const PAD = 8;
const VIEWPORT_MARGIN = 16;
const GAP = 14;

function clamp(val: number, min: number, max: number): number {
  if (max < min) return min;
  return Math.max(min, Math.min(max, val));
}

function computePopoverStyle(
  targetRect: RectBox | null,
  placement: TourPlacement,
  cardWidth: number,
  cardHeight: number,
): CSSProperties {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const maxLeft = vw - cardWidth - VIEWPORT_MARGIN;
  const maxTop = vh - cardHeight - VIEWPORT_MARGIN;

  if (!targetRect || placement === 'center') {
    return {
      top: clamp(Math.round((vh - cardHeight) / 2), VIEWPORT_MARGIN, maxTop),
      left: clamp(Math.round((vw - cardWidth) / 2), VIEWPORT_MARGIN, maxLeft),
    };
  }

  const box: RectBox = {
    top: targetRect.top - PAD,
    left: targetRect.left - PAD,
    width: targetRect.width + PAD * 2,
    height: targetRect.height + PAD * 2,
  };

  const spaceBelow = vh - (box.top + box.height) - VIEWPORT_MARGIN;
  const spaceAbove = box.top - VIEWPORT_MARGIN;
  const spaceRight = vw - (box.left + box.width) - VIEWPORT_MARGIN;
  const spaceLeft = box.left - VIEWPORT_MARGIN;

  let chosen: TourPlacement = placement;
  if (chosen === 'bottom' && spaceBelow < cardHeight + GAP && spaceAbove > spaceBelow) {
    chosen = 'top';
  } else if (chosen === 'top' && spaceAbove < cardHeight + GAP && spaceBelow > spaceAbove) {
    chosen = 'bottom';
  } else if (chosen === 'right' && spaceRight < cardWidth + GAP) {
    chosen = spaceLeft >= cardWidth + GAP ? 'left' : spaceBelow >= cardHeight + GAP ? 'bottom' : 'top';
  } else if (chosen === 'left' && spaceLeft < cardWidth + GAP) {
    chosen = spaceRight >= cardWidth + GAP ? 'right' : spaceBelow >= cardHeight + GAP ? 'bottom' : 'top';
  }

  let top = VIEWPORT_MARGIN;
  let left = VIEWPORT_MARGIN;

  if (chosen === 'bottom') {
    top = box.top + box.height + GAP;
    left = box.left + box.width / 2 - cardWidth / 2;
  } else if (chosen === 'top') {
    top = box.top - cardHeight - GAP;
    left = box.left + box.width / 2 - cardWidth / 2;
  } else if (chosen === 'right') {
    top = box.top + 8;
    left = box.left + box.width + GAP;
  } else if (chosen === 'left') {
    top = box.top + 8;
    left = box.left - cardWidth - GAP;
  }

  return {
    top: Math.round(clamp(top, VIEWPORT_MARGIN, maxTop)),
    left: Math.round(clamp(left, VIEWPORT_MARGIN, maxLeft)),
  };
}

export function GuidedTourOverlay() {
  const {
    isOpen,
    isPromptOpen,
    activeTour,
    resolvedSteps,
    stepIndex,
    acceptTourPrompt,
    declineTourPrompt,
    nextStep,
    prevStep,
    goToStep,
    closeTour,
    resetAllTours,
  } = useTour();

  const cardRef = useRef<HTMLDivElement | null>(null);
  const [targetRect, setTargetRect] = useState<RectBox | null>(null);
  const [cardSize, setCardSize] = useState<{ width: number; height: number }>({ width: 380, height: 240 });

  const step = isOpen && resolvedSteps.length > 0 ? resolvedSteps[stepIndex] ?? resolvedSteps[0] : null;
  const isFirst = stepIndex === 0;
  const isLast = step ? stepIndex >= resolvedSteps.length - 1 : true;

  // Scroll target into view gently when changing steps.
  useEffect(() => {
    if (!isOpen || !step?.selector) {
      setTargetRect(null);
      return;
    }
    const el = document.querySelector(step.selector);
    if (!el) {
      setTargetRect(null);
      return;
    }
    const rect = el.getBoundingClientRect();
    const outOfView = rect.top < 72 || rect.bottom > window.innerHeight - 80;
    if (outOfView) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
    }
  }, [isOpen, step?.id, step?.selector]);

  // Measure target rect + card rect on mount, step change, scroll, and resize.
  useLayoutEffect(() => {
    if (!isOpen || !step) return;
    let rafId = 0;

    const measure = () => {
      rafId = 0;
      if (cardRef.current) {
        const cr = cardRef.current.getBoundingClientRect();
        if (cr.width > 0 && cr.height > 0) {
          setCardSize((prev) =>
            Math.abs(prev.width - cr.width) > 1 || Math.abs(prev.height - cr.height) > 1
              ? { width: cr.width, height: cr.height }
              : prev,
          );
        }
      }
      if (!step.selector) {
        setTargetRect(null);
        return;
      }
      const el = document.querySelector(step.selector);
      if (!el) {
        setTargetRect(null);
        return;
      }
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) {
        setTargetRect(null);
        return;
      }
      setTargetRect({ top: r.top, left: r.left, width: r.width, height: r.height });
    };

    const scheduleMeasure = () => {
      if (!rafId) rafId = window.requestAnimationFrame(measure);
    };

    measure();
    const lateTimer = window.setTimeout(measure, 180);
    window.addEventListener('resize', scheduleMeasure);
    window.addEventListener('scroll', scheduleMeasure, true);
    return () => {
      window.clearTimeout(lateTimer);
      window.removeEventListener('resize', scheduleMeasure);
      window.removeEventListener('scroll', scheduleMeasure, true);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [isOpen, step]);

  // Keyboard navigation (Escape closes, ArrowLeft advances in RTL, ArrowRight goes back).
  useEffect(() => {
    if (!isOpen && !isPromptOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        if (isPromptOpen && !isOpen) declineTourPrompt();
        else closeTour(true);
      } else if (isOpen && e.key === 'ArrowLeft') {
        e.preventDefault();
        nextStep();
      } else if (isOpen && e.key === 'ArrowRight') {
        e.preventDefault();
        prevStep();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOpen, isPromptOpen, closeTour, declineTourPrompt, nextStep, prevStep]);

  if (isPromptOpen && !isOpen) {
    const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
    const effectiveWidth = Math.min(410, Math.max(280, vw - VIEWPORT_MARGIN * 2));
    const promptStyle = computePopoverStyle(null, 'center', effectiveWidth, 240);
    return createPortal(
      <div className="ps-tour-root" role="dialog" aria-modal="true" aria-labelledby="ps-tour-ask-title">
        <div className="ps-tour-backdrop is-dimmed" onClick={declineTourPrompt} aria-hidden="true" />
        <div
          className="ps-tour-card"
          style={{
            ...promptStyle,
            width: effectiveWidth,
          }}
        >
          <div className="ps-tour-head">
            <div className="ps-tour-meta">
              <span className="ps-tour-badge">راهنمای سامانه پارسنس</span>
              {activeTour?.pageLabel ? <span className="ps-tour-page">{activeTour.pageLabel}</span> : null}
            </div>
            <button
              type="button"
              className="ps-tour-close"
              onClick={declineTourPrompt}
              aria-label="بستن"
              title="بستن"
            >
              <Icon name="close" size="sm" />
            </button>
          </div>

          <h2 id="ps-tour-ask-title" className="ps-tour-title">
            آیا به راهنمای گام‌به‌گام نیاز دارید؟
          </h2>

          <p className="ps-tour-desc">
            می‌توانیم بخش‌های مختلف سامانه را قدم‌به‌قدم به شما معرفی کنیم. اگر اکنون نیازی ندارید، هر زمان دیگر از دکمه «راهنما» در نوار بالا قابل دسترسی است.
          </p>

          <div className="ps-tour-foot" style={{ justifyContent: 'flex-end' }}>
            <div className="ps-tour-actions">
              <Button variant="line" size="sm" onClick={declineTourPrompt}>
                نه، نیازی نیست
              </Button>
              <Button variant="primary" size="sm" onClick={acceptTourPrompt}>
                بله، راهنما را نشان بده
              </Button>
            </div>
          </div>
        </div>
      </div>,
      document.body,
    );
  }

  if (!isOpen || !step || !activeTour) return null;

  const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
  const effectiveWidth = Math.min(392, Math.max(280, vw - VIEWPORT_MARGIN * 2));
  const popoverStyle = computePopoverStyle(
    targetRect,
    step.placement ?? (targetRect ? 'bottom' : 'center'),
    effectiveWidth,
    cardSize.height,
  );

  return createPortal(
    <div className="ps-tour-root" role="dialog" aria-modal="true" aria-labelledby="ps-tour-title">
      {/* Clickable dim layer for closing; if spotlight exists, spotlight provides the cutout shadow. */}
      <div
        className={['ps-tour-backdrop', targetRect ? 'is-passthrough' : 'is-dimmed'].join(' ')}
        onClick={() => closeTour(true)}
        aria-hidden="true"
      />

      {targetRect ? (
        <div
          className="ps-tour-spotlight"
          style={{
            top: Math.max(4, targetRect.top - PAD),
            left: Math.max(4, targetRect.left - PAD),
            width: targetRect.width + PAD * 2,
            height: targetRect.height + PAD * 2,
          }}
          aria-hidden="true"
        />
      ) : null}

      <div
        ref={cardRef}
        className="ps-tour-card"
        style={{
          ...popoverStyle,
          width: effectiveWidth,
        }}
      >
        <div className="ps-tour-head">
          <div className="ps-tour-meta">
            <span className="ps-tour-badge">
              گام {faNum(stepIndex + 1)} از {faNum(resolvedSteps.length)}
            </span>
            <span className="ps-tour-page">{activeTour.pageLabel}</span>
          </div>
          <button
            type="button"
            className="ps-tour-close"
            onClick={() => closeTour(true)}
            aria-label="بستن راهنما"
            title="بستن راهنما"
          >
            <Icon name="close" size="sm" />
          </button>
        </div>

        <h2 id="ps-tour-title" className="ps-tour-title">
          {step.title}
        </h2>

        <p className="ps-tour-desc">{step.description}</p>

        {step.tip ? (
          <div className="ps-tour-tip">
            <Icon name="info" size="sm" />
            <span>{step.tip}</span>
          </div>
        ) : null}

        {resolvedSteps.length > 1 ? (
          <div className="ps-tour-dots" role="tablist" aria-label="مراحل راهنما">
            {resolvedSteps.map((s, idx) => (
              <button
                key={s.id}
                type="button"
                role="tab"
                aria-selected={idx === stepIndex}
                aria-label={`گام ${faNum(idx + 1)}: ${s.title}`}
                className={['ps-tour-dot', idx === stepIndex ? 'is-active' : ''].filter(Boolean).join(' ')}
                onClick={() => goToStep(idx)}
              />
            ))}
          </div>
        ) : null}

        <div className="ps-tour-foot">
          <div className="ps-tour-foot-start">
            <button type="button" className="ps-tour-link" onClick={() => closeTour(true)}>
              رد شدن
            </button>
            {isLast ? (
              <button type="button" className="ps-tour-link" onClick={resetAllTours}>
                شروع مجدد همه راهنماها
              </button>
            ) : null}
          </div>

          <div className="ps-tour-actions">
            {!isFirst ? (
              <Button variant="line" size="sm" onClick={prevStep}>
                قبلی
              </Button>
            ) : null}
            <Button variant="primary" size="sm" onClick={nextStep}>
              {isLast ? 'متوجه شدم!' : 'بعدی'}
            </Button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
