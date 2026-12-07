import { Link, useLocation, useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthContext';
import { Button } from '../components/ui/Button';
import { Icon } from '../components/ui/Icon';
import { Ltr } from '../components/ui/primitives';

/** Concept 5 Screen 15: Styled 404 Not Found state (standalone or embedded inside AppShell). */
export function NotFoundPage({ embedded = false }: { embedded?: boolean }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const homePath = user?.is_platform_staff ? '/platform/orgs' : '/';

  return (
    <main className={['err-wrap', embedded ? 'err-wrap--embedded' : ''].filter(Boolean).join(' ')}>
      <section className="err-card" aria-labelledby="err-404-title">
        <span className="err-card__code">
          <Icon name="search" size="sm" />
          خطای ۴۰۴
        </span>
        <h1 id="err-404-title" className="err-card__title">
          این صفحه یا جایگاه پیدا نشد
        </h1>
        <p className="err-card__desc">
          نشانی درخواستی در این سازمان وجود ندارد یا جایگاه حذف و به گروه دیگری منتقل شده است.
        </p>

        <div className="err-facts">
          <div className="err-fact">
            <span className="err-fact__k">مسیر درخواستی</span>
            <span className="err-fact__v">
              <Ltr>{location.pathname}</Ltr>
            </span>
          </div>
          <div className="err-fact">
            <span className="err-fact__k">سازمان فعال</span>
            <span className="err-fact__v">{user?.org_name ?? 'خارج از نشست سازمانی'}</span>
          </div>
          <div className="err-fact">
            <span className="err-fact__k">راهکار</span>
            <span className="err-fact__v">بازگشت به داشبورد یا گروه‌ها</span>
          </div>
        </div>

        <div className="err-actions">
          <Button onClick={() => navigate(homePath, { replace: true })}>
            <Icon name="home" size="sm" />
            بازگشت به داشبورد زنده
          </Button>
          <Link to="/groups" style={{ textDecoration: 'none' }}>
            <Button variant="line">مشاهده فهرست گروه‌ها</Button>
          </Link>
        </div>
      </section>
    </main>
  );
}
