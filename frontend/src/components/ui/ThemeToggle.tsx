import { useTheme } from '../../theme/useTheme';
import { Button } from './Button';
import { Icon } from './Icon';

export function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const label = theme === 'dark' ? 'تم روشن (کتان و آبی کاشی)' : 'تم شب (شیشه‌دودی مریم‌گلی)';
  return (
    <Button variant="ghost" size="icon" onClick={toggle} aria-label={label} title={label}>
      <Icon name={theme === 'dark' ? 'sun' : 'moon'} />
    </Button>
  );
}
