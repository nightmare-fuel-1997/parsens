# فرانت‌اند پارسنس (`React 19 + TypeScript + Vite`)

پیاده‌سازی طرح پنجم: «کتان و آبی کاشی» (تم روز) و «شیشه‌دودی مریم‌گلی» (تم شب).

## اجرا

```powershell
cd frontend
npm install
npm run dev        # http://localhost:5173
```

در حالت توسعه، درخواست‌های `/api` و `/ws` به بک‌اند در `http://localhost:8000` فرستاده می‌شوند. برای نشانی دیگر، `PARSENSE_API_URL` را تنظیم کنید.

| دستور | کار |
|---|---|
| `npm run typecheck` | بررسی نوع‌ها |
| `npm run build` | بررسی نوع‌ها و ساخت خروجی در `dist/` |
| `npm run preview` | اجرای خروجی ساخته‌شده |

## ساختار

```
src/
├── styles/        tokens.css (دو تم)، base.css (reset با :where)، ui.css، shell.css، login.css
├── theme/         useTheme.ts
├── lib/           api.ts (JWT و refresh)، errors.ts، format.ts (شمسی، Asia/Tehran)، useCountdown.ts
├── auth/          AuthContext.tsx، types.ts
├── components/ui/ Button، Card، Pill، Num، Ltr، Skeleton، ErrorCard، SegmentedControl، OtpInput، Icon، ThemeToggle
├── layouts/       AppShell (TopBar در دسکتاپ، BottomTabBar در موبایل، جابه‌جایی سازمان)
└── pages/         Login، Dashboard (اسکلت)، Placeholder، NotFound
```

## قراردادها

- تم فقط با `data-theme` روی `<html>` عوض می‌شود و هیچ کامپوننتی شرط تم ندارد.
- هر عدد با واحد از `Num` می‌گذرد تا علامت منفی جابه‌جا نشود.
- متن روی سطح‌های `--fill`، `--accent` و `--warn` همیشه از `--on-*` می‌آید.
- توکن دسترسی فقط در حافظه است. توکن refresh در `localStorage` می‌ماند تا نشست بعد از بارگذاری دوباره حفظ شود.

## وضعیت

- انجام‌شده: توکن‌ها و دو تم، کامپوننت‌های پایه، ورود با رمز عبور، ورود با کد یک‌بارمصرف، TOTP کارکنان، بازیابی نشست، جابه‌جایی سازمان، پوسته‌ی دسکتاپ و موبایل.
- بعدی: اتصال داشبورد به `/api/v1/slots/` و `ws/alerts/`، جزئیات جایگاه، مرکز هشدارها، کنسول پلتفرم و سرو کردن `dist/` از nginx.
