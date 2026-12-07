import { useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthContext';
import { orgRoleLabel } from '../auth/permissions';
import { Button } from '../components/ui/Button';
import { Icon } from '../components/ui/Icon';

interface ForbiddenPageProps {
  resourceLabel?: string;
}

/** Concept 5 Screen 15: 403 Forbidden state for AccountRoleScope or read-only support session restrictions. */
export function ForbiddenPage({ resourceLabel = 'این گروه یا جایگاه پایش' }: ForbiddenPageProps) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const roleName = orgRoleLabel(user?.roles?.[0]);

  return (
    <section className="err-wrap err-wrap--embedded" aria-labelledby="err-403-title">
      <div className="err-card">
        <span className="err-card__code err-card__code--warn">
          <Icon name="lock" size="sm" />
          خطای ۴۰۳
        </span>
        <h1 id="err-403-title" className="err-card__title">
          دسترسی به این بخش محدود شده است
        </h1>
        <p className="err-card__desc">
          محدوده دسترسی تعریف‌شده برای حساب شما یا سطح نقش فعلی شامل {resourceLabel} نمی‌شود و امکان مشاهده یا
          اعمال تغییر در این محدوده وجود ندارد.
        </p>

        <div className="err-facts">
          <div className="err-fact">
            <span className="err-fact__k">نقش فعلی</span>
            <span className="err-fact__v">{roleName}</span>
          </div>
          <div className="err-fact">
            <span className="err-fact__k">دامنه مجاز</span>
            <span className="err-fact__v">محدود به گروه‌های تخصیص‌یافته</span>
          </div>
          <div className="err-fact">
            <span className="err-fact__k">درخواست مجوز</span>
            <span className="err-fact__v">هماهنگی با مالک سازمان</span>
          </div>
        </div>

        <div className="err-actions">
          <Button onClick={() => navigate('/', { replace: true })}>
            <Icon name="home" size="sm" />
            بازگشت به داشبورد زنده
          </Button>
          <Button variant="line" onClick={() => navigate('/members')}>
            <Icon name="users" size="sm" />
            مشاهده اعضا و نقش‌ها
          </Button>
        </div>
      </div>
    </section>
  );
}
