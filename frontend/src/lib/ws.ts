import { tokens, wsUrl } from './api';

export type WsState = 'connecting' | 'connected' | 'reconnecting' | 'disconnected' | 'forbidden';

export interface SocketCallbacks {
  onStateChange?: (state: WsState, reconnectInSec: number) => void;
  onMessage?: (payload: unknown) => void;
}

const BACKOFF_SEC = [2, 4, 8, 16, 30];
const IS_MOCK = import.meta.env.DEV && import.meta.env.MODE === 'mock';

/**
 * Managed WebSocket wrapper for `/ws/alerts/` and `/ws/slots/{id}/telemetry`.
 * Handles JWT `?token=`, exponential backoff, `4401` single token refresh, and `4403`/`4429`.
 * In Vite `--mode mock`, runs a zero-error local transport without opening a real socket.
 */
export class ParsenseSocket {
  private readonly path: string;
  private readonly cb: SocketCallbacks;
  private ws: WebSocket | null = null;
  private closedByCaller = false;
  private attempt = 0;
  private openSeq = 0;
  private tickTimer: number | null = null;
  private countdownSec = 0;

  constructor(path: string, cb: SocketCallbacks) {
    this.path = path;
    this.cb = cb;
  }

  connect() {
    this.closedByCaller = false;
    this.clearTimers();

    if (IS_MOCK) {
      this.cb.onStateChange?.('connected', 0);
      return;
    }

    void this.openSocket();
  }

  disconnect() {
    this.closedByCaller = true;
    this.openSeq += 1;
    this.clearTimers();
    if (this.ws) {
      this.ws.close(1000, 'caller disconnect');
      this.ws = null;
    }
    this.cb.onStateChange?.('disconnected', 0);
  }

  /** Used in mock/dev tests to verify ConnectionBanner & backoff UI without backend. */
  simulateDrop(seconds = 8) {
    if (!IS_MOCK) {
      this.ws?.close(4000, 'simulated drop');
      return;
    }
    this.clearTimers();
    this.startCountdown(seconds, () => {
      if (!this.closedByCaller) this.cb.onStateChange?.('connected', 0);
    });
  }

  private async openSocket(refreshedOnce = false) {
    if (this.closedByCaller) return;
    const seq = ++this.openSeq;
    if (this.ws) {
      const prev = this.ws;
      this.ws = null;
      try {
        prev.close(1000, 'replacing socket');
      } catch {
        /* ignore */
      }
    }
    this.cb.onStateChange?.(this.attempt === 0 ? 'connecting' : 'reconnecting', 0);
    const url = await wsUrl(this.path);
    if (!url || this.closedByCaller || seq !== this.openSeq) {
      if (!this.closedByCaller && seq === this.openSeq) this.scheduleRetry();
      return;
    }

    let sock: WebSocket;
    try {
      sock = new WebSocket(url);
    } catch {
      this.scheduleRetry();
      return;
    }
    this.ws = sock;

    sock.onopen = () => {
      if (this.ws !== sock) return;
      this.attempt = 0;
      this.clearTimers();
      this.cb.onStateChange?.('connected', 0);
    };

    sock.onerror = () => {
      // Handled via onclose backoff; explicit listener avoids unhandled noise.
    };

    sock.onmessage = (evt) => {
      if (this.ws !== sock) return;
      try {
        this.cb.onMessage?.(JSON.parse(String(evt.data)));
      } catch {
        this.cb.onMessage?.(evt.data);
      }
    };

    sock.onclose = async (evt) => {
      if (this.ws !== sock || this.closedByCaller) return;
      this.ws = null;
      if (evt.code === 4403) {
        this.cb.onStateChange?.('forbidden', 0);
        return;
      }
      if (evt.code === 4401 && !refreshedOnce) {
        if (tokens.scopedAccess) {
          this.cb.onStateChange?.('forbidden', 0);
          return;
        }
        const fresh = await tokens.forceRefresh();
        if (fresh && !this.closedByCaller) {
          void this.openSocket(true);
          return;
        }
      }
      const delay = evt.code === 4429 ? 30 : BACKOFF_SEC[Math.min(this.attempt, BACKOFF_SEC.length - 1)];
      this.attempt += 1;
      this.scheduleRetry(delay);
    };
  }

  private scheduleRetry(forcedDelay?: number) {
    if (this.closedByCaller) return;
    const delay = forcedDelay ?? BACKOFF_SEC[Math.min(this.attempt, BACKOFF_SEC.length - 1)];
    if (forcedDelay === undefined) this.attempt += 1;
    this.startCountdown(delay, () => {
      void this.openSocket();
    });
  }

  private startCountdown(seconds: number, onReady: () => void) {
    this.clearTimers();
    this.countdownSec = seconds;
    this.cb.onStateChange?.('reconnecting', this.countdownSec);
    this.tickTimer = window.setInterval(() => {
      this.countdownSec = Math.max(0, this.countdownSec - 1);
      this.cb.onStateChange?.('reconnecting', this.countdownSec);
      if (this.countdownSec <= 0) {
        this.clearTimers();
        onReady();
      }
    }, 1000);
  }

  private clearTimers() {
    if (this.tickTimer !== null) {
      window.clearInterval(this.tickTimer);
      this.tickTimer = null;
    }
  }
}
