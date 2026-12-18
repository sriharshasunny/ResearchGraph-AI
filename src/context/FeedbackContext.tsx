import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { AlertCircle, CheckCircle2, Info, TriangleAlert, X } from 'lucide-react';
import { performConfirmedAction } from '../lib/feedbackBehavior';
import { FeedbackContext, getFeedbackErrorMessage, useFeedback, type ConfirmRequest, type NotificationInput, type NotificationItem, type NotificationType } from './feedbackStore';

const DEFAULT_DURATION = 5200;

const makeId = () => globalThis.crypto?.randomUUID?.() ?? `notice-${Date.now()}-${Math.random().toString(36).slice(2)}`;

export const FeedbackProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [confirmRequest, setConfirmRequest] = useState<ConfirmRequest | null>(null);
  const [confirming, setConfirming] = useState(false);
  const confirmBusy = useRef(false);
  const confirmResolver = useRef<((confirmed: boolean) => void) | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const wasOpen = useRef(false);

  const notify = useCallback((notification: NotificationInput) => {
    const id = makeId();
    setNotifications((current) => [...current, { ...notification, id }].slice(-5));
    return id;
  }, []);

  const dismissNotification = useCallback((id: string) => {
    setNotifications((current) => current.filter((item) => item.id !== id));
  }, []);

  const closeConfirm = useCallback((confirmed: boolean) => {
    setConfirmRequest(null);
    setConfirming(false);
    confirmBusy.current = false;
    confirmResolver.current?.(confirmed);
    confirmResolver.current = null;
  }, []);

  const confirm = useCallback((request: ConfirmRequest) => new Promise<boolean>((resolve) => {
    if (confirmResolver.current) {
      resolve(false);
      return;
    }
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    confirmResolver.current = resolve;
    setConfirmRequest(request);
  }), []);

  const runConfirm = useCallback(async () => {
    if (!confirmRequest || confirmBusy.current) return;
    setConfirming(true);
    const succeeded = await performConfirmedAction(confirmBusy, confirmRequest.onConfirm, (error) => {
      notify({
        type: 'error',
        title: 'Could not complete this action',
        description: getFeedbackErrorMessage(error, 'Please try again.'),
        duration: 0,
      });
    });
    if (succeeded) closeConfirm(true);
    else {
      setConfirming(false);
    }
  }, [closeConfirm, confirmRequest, notify]);
  const runConfirmAction = useCallback(() => { void runConfirm(); }, [runConfirm]);

  useEffect(() => {
    if (confirmRequest) {
      wasOpen.current = true;
      return;
    }
    if (wasOpen.current) {
      wasOpen.current = false;
      const target = opener.current;
      opener.current = null;
      requestAnimationFrame(() => target?.isConnected && target.focus());
    }
  }, [confirmRequest]);

  useEffect(() => () => {
    confirmResolver.current?.(false);
    confirmResolver.current = null;
  }, []);

  const value = { notify, dismissNotification, confirm, notifications, confirmRequest, confirming, runConfirm: runConfirmAction, closeConfirm };
  return <FeedbackContext.Provider value={value}>{children}</FeedbackContext.Provider>;
};

const NotificationIcon: React.FC<{ type: NotificationType }> = ({ type }) => {
  const iconClass = 'h-[18px] w-[18px]';
  if (type === 'success') return <CheckCircle2 className={iconClass} />;
  if (type === 'error') return <AlertCircle className={iconClass} />;
  if (type === 'warning') return <TriangleAlert className={iconClass} />;
  return <Info className={iconClass} />;
};

const NotificationCard: React.FC<{
  notification: NotificationItem;
  dismiss: (id: string) => void;
}> = ({ notification, dismiss }) => {
  const reducedMotion = useReducedMotion();
  const duration = notification.duration ?? DEFAULT_DURATION;
  const [paused, setPaused] = useState(false);
  const remaining = useRef(duration);
  const startedAt = useRef(0);

  useEffect(() => {
    if (duration <= 0 || paused) return;
    startedAt.current = Date.now();
    const timer = window.setTimeout(() => dismiss(notification.id), remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(0, remaining.current - (Date.now() - startedAt.current));
    };
  }, [dismiss, duration, notification.id, paused]);

  return (
    <motion.article
      layout={!reducedMotion}
      initial={reducedMotion ? { opacity: 0 } : { opacity: 0, x: 20, scale: 0.97, filter: 'blur(8px)' }}
      animate={{ opacity: 1, x: 0, scale: 1, filter: 'blur(0px)' }}
      exit={reducedMotion ? { opacity: 0 } : { opacity: 0, x: 16, scale: 0.98, filter: 'blur(6px)' }}
      transition={{ type: 'spring', stiffness: 380, damping: 32, mass: 0.82 }}
      role={notification.type === 'error' ? 'alert' : 'status'}
      aria-live={notification.type === 'error' ? 'assertive' : 'polite'}
      className={`rg-notification rg-notification-${notification.type}`}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocusCapture={() => setPaused(true)}
      onBlurCapture={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setPaused(false);
      }}
    >
      <span className="rg-notification-icon" aria-hidden="true">{notification.icon || <NotificationIcon type={notification.type} />}</span>
      <span className="rg-notification-copy">
        <strong>{notification.title}</strong>
        {notification.description && <span>{notification.description}</span>}
      </span>
      <button type="button" className="rg-notification-dismiss" aria-label="Dismiss notification" onClick={() => dismiss(notification.id)}>
        <X className="h-4 w-4" />
      </button>
      {duration > 0 && <span className="rg-notification-progress" style={{ animationDuration: `${duration}ms`, animationPlayState: paused ? 'paused' : 'running' }} />}
    </motion.article>
  );
};

const ConfirmDialog: React.FC<{
  request: ConfirmRequest | null;
  confirming: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}> = ({ request, confirming, onCancel, onConfirm }) => {
  const confirmButton = useRef<HTMLButtonElement | null>(null);
  const dialog = useRef<HTMLDivElement | null>(null);
  const reducedMotion = useReducedMotion();

  useEffect(() => {
    if (!request) return;
    if (confirming) dialog.current?.focus();
    else confirmButton.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        if (!confirming) onCancel();
      }
      if (event.key !== 'Tab' || !dialog.current) return;
      const focusable = Array.from(dialog.current.querySelectorAll<HTMLElement>('button:not([disabled])'));
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [confirming, onCancel, request]);

  return (
    <AnimatePresence>
      {request && (
        <motion.div className="rg-confirm-backdrop" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={(event) => { if (event.target === event.currentTarget && !confirming) onCancel(); }}>
          <motion.div
            ref={dialog}
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="rg-confirm-title"
            aria-describedby="rg-confirm-description"
            tabIndex={-1}
            className="rg-confirm-dialog"
            initial={reducedMotion ? { opacity: 0 } : { opacity: 0, scale: 0.97, y: 8, filter: 'blur(8px)' }}
            animate={{ opacity: 1, scale: 1, y: 0, filter: 'blur(0px)' }}
            exit={reducedMotion ? { opacity: 0 } : { opacity: 0, scale: 0.98, y: 5, filter: 'blur(5px)' }}
            transition={{ type: 'spring', stiffness: 340, damping: 30 }}
          >
            <div className={`rg-confirm-symbol ${request.variant === 'destructive' ? 'rg-confirm-symbol-destructive' : ''}`} aria-hidden="true">{request.variant === 'destructive' ? <TriangleAlert className="h-5 w-5" /> : <Info className="h-5 w-5" />}</div>
            <h2 id="rg-confirm-title">{request.title}</h2>
            <p id="rg-confirm-description">{request.description}</p>
            <div className="rg-confirm-actions">
              <button type="button" disabled={confirming} onClick={onCancel} className="rg-confirm-cancel">{request.cancelLabel || 'Cancel'}</button>
              <button ref={confirmButton} type="button" disabled={confirming} onClick={onConfirm} className={`rg-confirm-submit ${request.variant === 'destructive' ? 'is-destructive' : ''}`}>
                {confirming && <span className="rg-confirm-spinner" aria-hidden="true" />}
                {confirming ? 'Working…' : request.confirmLabel || 'Confirm'}
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};

export const FeedbackViewport: React.FC = () => {
  const { notifications, dismissNotification, confirmRequest, confirming, closeConfirm, runConfirm } = useFeedback();
  const onCancel = useCallback(() => closeConfirm(false), [closeConfirm]);
  return (
    <>
      <div className="rg-notification-viewport" aria-label="Notifications">
        <AnimatePresence initial={false}>
          {notifications.map((notification) => <NotificationCard key={notification.id} notification={notification} dismiss={dismissNotification} />)}
        </AnimatePresence>
      </div>
      <ConfirmDialog request={confirmRequest} confirming={confirming} onCancel={onCancel} onConfirm={runConfirm} />
    </>
  );
};
