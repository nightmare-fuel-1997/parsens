import { Card, Skeleton } from '../ui/primitives';

/** Zero-CLS Concept 5 skeleton matching both desktop ribbon+hero+bands and mobile radial fleet card. */
export function DashboardSkeleton({ orgName }: { orgName?: string | null }) {
  return (
    <div className="db-wrap" aria-busy="true" aria-label="در حال بارگذاری داشبورد">
      <span className="visually-hidden">در حال بارگذاری داده‌های زنده جایگاه‌ها</span>

      <div className="db-head">
        <div>
          <h1 className="db-head__title">داشبورد زنده پایش محیطی</h1>
          <p className="db-head__sub">{orgName ? `${orgName} · دریافت وضعیت ناوگان…` : 'در حال دریافت اطلاعات…'}</p>
        </div>
        <div className="db-head__actions">
          <Skeleton width={110} height={36} radius={12} />
          <Skeleton width={132} height={36} radius={12} />
        </div>
      </div>

      {/* Desktop Fleet Ribbon Skeleton */}
      <div className="db-ribbon">
        <Skeleton height={10} radius={99} />
        <div className="db-kpis">
          {[100, 92, 88, 118, 96, 120].map((w, i) => (
            <Skeleton key={i} width={w} height={30} radius={99} />
          ))}
        </div>
      </div>

      {/* Mobile Radial + 3×2 Grid Skeleton */}
      <div className="db-mfleet">
        <div className="db-mfleet__top">
          <Skeleton width={74} height={74} radius={99} />
          <div className="stack" style={{ flex: 1 }}>
            <Skeleton width="62%" height={16} />
            <Skeleton width="44%" height={12} />
          </div>
        </div>
        <div className="db-mfleet__grid">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <Skeleton key={i} height={46} radius={12} />
          ))}
        </div>
      </div>

      {/* Focused Slot Hero Skeleton */}
      <div className="db-hero">
        <div className="stack">
          <Skeleton width="42%" height={12} />
          <Skeleton width="72%" height={24} />
          <div className="db-hero__readings">
            <Skeleton height={86} radius={12} />
            <Skeleton height={86} radius={12} />
          </div>
        </div>
        <Skeleton height={210} radius={14} />
        <Skeleton height={210} radius={14} />
      </div>

      {/* Group Bands Skeleton */}
      <div className="db-bands">
        {[0, 1].map((b) => (
          <Card key={b} className="stack">
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <Skeleton width="36%" height={18} />
              <Skeleton width="28%" height={10} radius={99} />
            </div>
            <div className="db-slots">
              {[0, 1, 2].map((s) => (
                <Skeleton key={s} height={122} radius={14} />
              ))}
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
