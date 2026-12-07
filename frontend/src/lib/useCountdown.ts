import { useEffect, useState } from 'react';

/** Seconds left until `target` (epoch ms); 0 when null or passed. Ticks once per second. */
export function useCountdown(target: number | null): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (target === null) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [target]);
  return target === null ? 0 : Math.max(0, Math.ceil((target - now) / 1000));
}
