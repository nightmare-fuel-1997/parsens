export type TourPlacement = 'top' | 'bottom' | 'left' | 'right' | 'center';
export type TourPreference = 'ask' | 'enabled' | 'declined';

export const TOUR_PREF_STORAGE_KEY = 'parsense.tour.pref.v1';

export function readTourPreference(
  storage: Pick<Storage, 'getItem'> | undefined = typeof window !== 'undefined' ? window.localStorage : undefined,
): TourPreference {
  try {
    const raw = storage?.getItem(TOUR_PREF_STORAGE_KEY);
    if (raw === 'enabled' || raw === 'declined') return raw;
    return 'ask';
  } catch {
    return 'ask';
  }
}

export function writeTourPreference(
  pref: TourPreference,
  storage: Pick<Storage, 'setItem'> | undefined = typeof window !== 'undefined' ? window.localStorage : undefined,
): void {
  try {
    storage?.setItem(TOUR_PREF_STORAGE_KEY, pref);
  } catch {
    // Ignore storage errors in restricted browsing modes.
  }
}

export interface TourStep {
  id: string;
  title: string;
  description: string;
  tip?: string;
  selector?: string;
  placement?: TourPlacement;
}

export interface TourDefinition {
  id: string;
  pageLabel: string;
  steps: TourStep[];
}

export const TOURS: Record<string, TourDefinition> = {
  'staff-orgs': {
    id: 'staff-orgs',
    pageLabel: 'کنسول پلتفرم · سازمان‌ها',
    steps: [
      {
        id: 'staff-orgs-welcome',
        title: 'خوش آمدید به کنسول مدیریت پارسنس',
        description:
          'اینجا بخش مدیریت مرکزی تیم پلتفرم است. در پارسنس ثبت‌نام آزاد وجود ندارد و همه سازمان‌های مشتری، سخت‌افزارها و نصب‌ها از همین کنسول کنترل می‌شوند.',
        tip: 'هر زمان نیاز به مرور دوباره داشتید، روی دکمه «راهنما» در نوار بالا بزنید.',
        placement: 'center',
      },
      {
        id: 'staff-orgs-nav',
        title: 'نوار بخش‌های کارکنان',
        description:
          'از این نوار بین سازمان‌ها، درخواست‌ها و کارهای نصب، موجودی سخت‌افزار کارخانه‌ای، جلسه‌های پشتیبانی و ثبت وقایع جابه‌جا می‌شوید.',
        selector: '[data-tour="staff-nav"]',
        placement: 'bottom',
      },
      {
        id: 'staff-orgs-kpis',
        title: 'شاخص‌های لحظه‌ای ناوگان',
        description:
          'تعداد سازمان‌های فعال، سنسورپک‌های متصل، درخواست‌های نصب در انتظار بررسی و جلسه‌های پشتیبانی باز را یک‌جا می‌بینید.',
        selector: '[data-tour="staff-orgs-kpis"]',
        placement: 'bottom',
      },
      {
        id: 'staff-orgs-create',
        title: 'ساخت سازمان جدید و حساب مالک',
        description:
          'برای شروع تست یا راه‌اندازی مشتری جدید، نام سازمان و شماره موبایل یا ایمیل مالک را وارد کنید. اگر رمز عبور اولیه بگذارید، مالک بلافاصله می‌تواند با رمز وارد شود.',
        tip: 'پیشنهاد برای اولین مرحله: یک سازمان تست بسازید و بعد به صفحه «موجودی سخت‌افزار» بروید.',
        selector: '[data-tour="staff-orgs-create"]',
        placement: 'right',
      },
      {
        id: 'staff-orgs-table',
        title: 'فهرست سازمان‌ها و ورود پشتیبانی',
        description:
          'تمام سازمان‌ها اینجا فهرست می‌شوند. با دکمه «ورود پشتیبانی» می‌توانید با دسترسی ثبت‌شده و فقط‌خواندنی (۳۰ دقیقه‌ای) داشبورد هر سازمان را بررسی کنید.',
        selector: '[data-tour="staff-orgs-table"]',
        placement: 'top',
      },
    ],
  },
  'staff-devices': {
    id: 'staff-devices',
    pageLabel: 'کنسول پلتفرم · سخت‌افزار',
    steps: [
      {
        id: 'staff-devices-intro',
        title: 'مدیریت چرخه عمر سنسورپک‌ها',
        description:
          'در این بخش هر پک سخت‌افزاری قبل از ارسال به محل با شناسه دستگاه و سریال سخت‌افزار ثبت می‌شود و وضعیت آن از ثبت در انبار تا اتصال و بازنشستگی رصد می‌گردد.',
        placement: 'center',
      },
      {
        id: 'staff-devices-register',
        title: 'ثبت سنسورپک و دریافت رمز یک‌بارنمایش',
        description:
          'با زدن «ثبت سنسورپک جدید»، دستگاه در انبار تعریف می‌شود و نام‌کاربری/رمز اتصال و کد اتصال نصاب فقط یک بار به شما نمایش داده می‌شود.',
        tip: 'حتماً کد اتصال و اعتبارنامه دستگاه را یادداشت کنید تا در مرحله نصب و اتصال شبیه‌ساز استفاده کنید.',
        selector: '[data-tour="staff-devices-register"]',
        placement: 'bottom',
      },
      {
        id: 'staff-devices-table',
        title: 'فهرست واحدها و فرمان‌های مستقیم',
        description:
          'روی هر ردیف کلیک کنید تا ستون کناری جزئیات نسخه تنظیمات، تاریخچه جابه‌جایی، چرخش رمز اتصال و ارسال فرمان‌های تست سلامت یا راه‌اندازی مجدد را ببینید.',
        selector: '[data-tour="staff-devices-table"]',
        placement: 'top',
      },
    ],
  },
  'staff-installations': {
    id: 'staff-installations',
    pageLabel: 'کنسول پلتفرم · نصب‌ها',
    steps: [
      {
        id: 'staff-install-intro',
        title: 'فرآیند درخواست و نصب میدانی',
        description:
          'مشتری از پنل خودش درخواست نصب می‌فرستد. در اینجا درخواست‌ها بررسی و به نصاب ارجاع می‌شوند، سپس نصاب سنسورپک را به جایگاه سازمان متصل می‌کند.',
        placement: 'center',
      },
      {
        id: 'staff-install-tabs',
        title: 'جابه‌جایی بین صف درخواست‌ها و کارهای نصاب',
        description:
          'در تب «درخواست‌های نصب» درخواست را تأیید و نصاب را تعیین کنید؛ سپس به تب «کارهای نصاب» بروید تا جلسه نصب ۱۵ دقیقه‌ای و اتصال سخت‌افزار را انجام دهید.',
        selector: '[data-tour="staff-install-tabs"]',
        placement: 'bottom',
      },
      {
        id: 'staff-install-list',
        title: 'عملیات بررسی، جلسه نصاب و اتصال',
        description:
          'پس از زدن «اتصال سخت‌افزار» با شناسه دستگاه و کد اتصال، سرور به‌صورت خودکار تنظیمات پایش را برای دستگاه ارسال و جایگاه را فعال می‌کند.',
        selector: '[data-tour="staff-install-list"]',
        placement: 'top',
      },
    ],
  },
  'staff-support': {
    id: 'staff-support',
    pageLabel: 'کنسول پلتفرم · پشتیبانی',
    steps: [
      {
        id: 'staff-support-main',
        title: 'جلسه‌های پشتیبانی ثبت‌شده',
        description:
          'برای حفظ امنیت سازمان‌ها، کارشناس پشتیبانی فقط با ثبت شماره تیکت و دلیل می‌تواند به‌مدت ۳۰ دقیقه وارد نمای فقط‌خواندنی یک سازمان شود و تغییر تنظیمات نیازمند اجازه مالک است.',
        placement: 'center',
      },
    ],
  },
  'staff-audit': {
    id: 'staff-audit',
    pageLabel: 'کنسول پلتفرم · ثبت وقایع',
    steps: [
      {
        id: 'staff-audit-main',
        title: 'ثبت وقایع سراسری پلتفرم',
        description:
          'تمام رخدادهای حساس شامل ساخت سازمان، ثبت سخت‌افزار، چرخش رمز دستگاه، شروع و پایان جلسه‌های پشتیبانی و تغییر تنظیمات به‌صورت تغییرناپذیر اینجا ثبت می‌شوند.',
        placement: 'center',
      },
    ],
  },
  'tenant-dashboard': {
    id: 'tenant-dashboard',
    pageLabel: 'پنل سازمان · داشبورد زنده',
    steps: [
      {
        id: 'tenant-welcome',
        title: 'خوش آمدید به داشبورد پایش محیطی پارسنس',
        description:
          'این نما وضعیت زنده دما، رطوبت و فشار (در صورت تجهیز سنسور) تمام جایگاه‌های سازمان شما را بدون نیاز به رفرش صفحه و به‌صورت بلادرنگ نمایش می‌دهد.',
        tip: 'هر موقع خواستید دوباره راهنمای این صفحه را ببینید، دکمه «راهنما» در نوار بالا همیشه در دسترس است.',
        placement: 'center',
      },
      {
        id: 'tenant-live-pill',
        title: 'وضعیت اتصال زنده سامانه',
        description:
          'این نشانگر سلامت ارتباط بلادرنگ دستگاه‌ها تا مرورگر شما را نشان می‌دهد. در صورت قطعی شبکه، بنر هشدار ظاهر شده و داده‌های ذخیره‌شده با علامت مشخص می‌مانند.',
        selector: '[data-tour="tenant-live-pill"]',
        placement: 'bottom',
      },
      {
        id: 'tenant-nav',
        title: 'بخش‌های مختلف پنل سازمان',
        description:
          'از اینجا به گروه‌ها و جایگاه‌ها، مرکز هشدارها، گزارش‌ها و خروجی شمسی، مدیریت اعضا و دسترسی‌ها، درخواست نصب و ثبت وقایع دسترسی دارید.',
        selector: '[data-tour="tenant-nav"]',
        placement: 'bottom',
      },
      {
        id: 'dashboard-empty',
        title: 'راه‌اندازی اولین جایگاه پایش',
        description:
          'چون این سازمان هنوز دستگاه فعالی ندارد، از همین بخش می‌توانید گروه‌ها (مثل سالن یا سردخانه) را تعریف کنید و اولین «درخواست نصب سخت‌افزار» را ثبت نمایید.',
        tip: 'پس از ثبت درخواست، از کنسول کارکنان آن را تأیید و سخت‌افزار را متصل کنید تا این صفحه فوراً زنده شود.',
        selector: '[data-tour="dashboard-empty"]',
        placement: 'bottom',
      },
      {
        id: 'dashboard-ribbon',
        title: 'نوار سلامت ناوگان و پایداری اتصال',
        description:
          'درصد پایداری اتصال و تفکیک فوری جایگاه‌های متصل، دارای هشدار، قطع ارتباط، بی‌صدا یا در انتظار نصب را نمایش می‌دهد.',
        selector: '[data-tour="dashboard-ribbon"]',
        placement: 'bottom',
      },
      {
        id: 'dashboard-filters',
        title: 'فیلتر گروه و وضعیت',
        description:
          'ناوگان را سریع بر اساس سالن/سردخانه یا وضعیت بحرانی و قطعی فیلتر کنید.',
        selector: '[data-tour="dashboard-filters"]',
        placement: 'bottom',
      },
      {
        id: 'dashboard-hero',
        title: 'کارت تمرکز زنده و نمودار ۲۴ ساعته',
        description:
          'خوانش لحظه‌ای جایگاه انتخاب‌شده، خط آستانه سقف، نقاط قطع بدون بازسازی مصنوعی و جهش‌های سریع دما را اینجا می‌بینید و می‌توانید هشدار را تأیید کنید.',
        selector: '[data-tour="dashboard-hero"]',
        placement: 'bottom',
      },
      {
        id: 'dashboard-slots',
        title: 'کارت جایگاه‌های پایش',
        description:
          'با کلیک روی نام هر کارت، نمودار بالا روی همان جایگاه متمرکز می‌شود و با گزینه «جزئیات» وارد پرونده کامل تنظیم آستانه و ارسال فرمان دستگاه می‌شوید.',
        selector: '[data-tour="dashboard-slots"]',
        placement: 'top',
      },
    ],
  },
  'tenant-slot-detail': {
    id: 'tenant-slot-detail',
    pageLabel: 'پرونده جایگاه',
    steps: [
      {
        id: 'slot-detail-main',
        title: 'پرونده کامل جایگاه پایش',
        description:
          'در این صفحه نمودار دقیق دما، رطوبت و فشار جایگاه، تنظیم آستانه‌های هشدار، پایش هوشمند جهش سریع (مهلت ۵۵ ثانیه‌ای ضد هشدار کاذب)، بی‌صداسازی تعمیرات و تست سلامت دستگاه انجام می‌شود.',
        tip: 'تعویض سخت‌افزار روی یک جایگاه تاریخچه قبلی را حفظ می‌کند و فقط دستگاه جدید به جایگاه متصل می‌شود.',
        placement: 'center',
      },
    ],
  },
  'tenant-groups': {
    id: 'tenant-groups',
    pageLabel: 'گروه‌ها و جایگاه‌ها',
    steps: [
      {
        id: 'groups-main',
        title: 'مدیریت گروه‌ها و جایگاه‌ها',
        description:
          'هر جایگاه نشان‌دهنده محل نصب یک سنسور در سازمان شماست و گروه‌ها برای دسته‌بندی سالن‌ها یا سردخانه‌ها استفاده می‌شوند. اینجا گروه می‌سازید، پروفیل آستانه می‌بینید و جایگاه‌ها را مدیریت می‌کنید.',
        placement: 'center',
      },
    ],
  },
  'tenant-alerts': {
    id: 'tenant-alerts',
    pageLabel: 'مرکز هشدارها',
    steps: [
      {
        id: 'alerts-main',
        title: 'مدیریت هشدارها و اطلاع‌رسانی پلکانی',
        description:
          'تمام هشدارهای آستانه، جهش سریع، قطع ارتباط و خطای سنسور اینجا جمع می‌شوند. می‌توانید هشدار را تأیید کنید، پنجره سکوت نگهداری تعریف کنید یا گیرندگان پیامک و ایمیل را تنظیم نمایید.',
        placement: 'center',
      },
    ],
  },
  'tenant-reports': {
    id: 'tenant-reports',
    pageLabel: 'گزارش‌ها و خروجی شمسی',
    steps: [
      {
        id: 'reports-main',
        title: 'تحلیل دوره‌ای و خروجی رسمی با تاریخ شمسی',
        description:
          'بازه زمانی و متریک مورد نظر را انتخاب کنید تا کمینه، بیشینه، میانگین و رویدادها بررسی شوند و خروجی اکسل یا فایل متنی با تقویم شمسی و زمان محلی تهران دانلود کنید.',
        placement: 'center',
      },
    ],
  },
  'tenant-members': {
    id: 'tenant-members',
    pageLabel: 'اعضا و دسترسی‌ها',
    steps: [
      {
        id: 'members-main',
        title: 'نقش‌ها و محدوده دسترسی اعضا',
        description:
          'اعضای سازمان با یکی از ۳ نقش مالک، اپراتور یا ناظر دعوت می‌شوند و می‌توانید دسترسی هر فرد را فقط به گروه‌ها یا جایگاه‌های مشخص محدود کنید.',
        placement: 'center',
      },
    ],
  },
  'tenant-install-requests': {
    id: 'tenant-install-requests',
    pageLabel: 'درخواست‌های نصب',
    steps: [
      {
        id: 'install-requests-main',
        title: 'ثبت و پیگیری درخواست نصب سخت‌افزار',
        description:
          'برای اضافه کردن سنسورهای جدید، تعداد و محل پیشنهادی را اینجا ثبت کنید. مراحل بررسی پشتیبانی، زمان‌بندی، اعزام نصاب و تحویل نهایی در همین صفحه ردیابی می‌شود.',
        placement: 'center',
      },
    ],
  },
  'tenant-audit': {
    id: 'tenant-audit',
    pageLabel: 'ثبت وقایع',
    steps: [
      {
        id: 'audit-main',
        title: 'تاریخچه ثبت وقایع سازمان',
        description:
          'تمام اقدامات کاربران سازمان (مثل تغییر آستانه، تأیید هشدار، بی‌صداسازی) و فعالیت جلسه‌های پشتیبانی یا نصاب با زمان دقیق ثبت می‌شوند.',
        placement: 'center',
      },
    ],
  },
};

export function resolveTourForPath(pathname: string): TourDefinition | null {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname;
  if (path === '/login' || path === '/staff/login' || path === '/forbidden') {
    return null;
  }
  if (path === '/platform' || path.startsWith('/platform/orgs')) return TOURS['staff-orgs'];
  if (path.startsWith('/platform/devices')) return TOURS['staff-devices'];
  if (path.startsWith('/platform/installations')) return TOURS['staff-installations'];
  if (path.startsWith('/platform/support')) return TOURS['staff-support'];
  if (path.startsWith('/platform/audit')) return TOURS['staff-audit'];

  if (path === '/') return TOURS['tenant-dashboard'];
  if (path.startsWith('/slots/')) return TOURS['tenant-slot-detail'];
  if (path.startsWith('/groups')) return TOURS['tenant-groups'];
  if (path.startsWith('/alerts')) return TOURS['tenant-alerts'];
  if (path.startsWith('/reports')) return TOURS['tenant-reports'];
  if (path.startsWith('/members')) return TOURS['tenant-members'];
  if (path.startsWith('/install-requests')) return TOURS['tenant-install-requests'];
  if (path.startsWith('/audit')) return TOURS['tenant-audit'];

  return null;
}

export function filterAvailableSteps(
  steps: TourStep[],
  hasElement: (selector: string) => boolean,
): TourStep[] {
  const filtered = steps.filter((step) => !step.selector || hasElement(step.selector));
  return filtered.length > 0 ? filtered : steps;
}
