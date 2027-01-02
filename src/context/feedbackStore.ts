import { createContext, useContext, type ReactNode } from 'react';

export type NotificationType = 'success' | 'error' | 'info' | 'warning';

export type NotificationInput = {
  type: NotificationType;
  title: string;
  description?: string;
  icon?: ReactNode;
  /** Milliseconds. Use 0 to keep the notification until dismissed. */
  duration?: number;
};

export type ConfirmRequest = {
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: 'normal' | 'destructive';
  onConfirm: () => void | Promise<void>;
};

export type NotificationItem = NotificationInput & { id: string };
export type FeedbackContextValue = {
  notify: (notification: NotificationInput) => string;
  dismissNotification: (id: string) => void;
  confirm: (request: ConfirmRequest) => Promise<boolean>;
  notifications: NotificationItem[];
  confirmRequest: ConfirmRequest | null;
  confirming: boolean;
  runConfirm: () => void;
  closeConfirm: (confirmed: boolean) => void;
};

export const FeedbackContext = createContext<FeedbackContextValue | null>(null);

export const getFeedbackErrorMessage = (error: unknown, fallback: string) =>
  error instanceof Error && error.message.trim() ? error.message : fallback;

export const useFeedback = () => {
  const value = useContext(FeedbackContext);
  if (!value) throw new Error('useFeedback must be used inside FeedbackProvider.');
  return value;
};

export const useGeminiConsent = () => {
  const { confirm } = useFeedback();
  return (description: string) => confirm({
    title: 'Allow Gemini for this request?',
    description,
    confirmLabel: 'Allow once',
    onConfirm: () => undefined,
  });
};
