import { useEffect, useRef } from 'react';
import * as Notifications from 'expo-notifications';
import { router, useRootNavigationState } from 'expo-router';
import { parseJobDeepLink } from '@onbusiness/shared-types';
import { config } from './config';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});

const JOB_ID = /^[A-Za-z0-9-]{8,64}$/;

/** The payload carries only job_id and the deep link; never the job token. */
export function jobIdFromNotification(
  data: Record<string, unknown> | undefined | null,
): string | null {
  if (!data) return null;
  const url = typeof data.url === 'string' ? data.url : null;
  if (url) {
    const fromUrl = parseJobDeepLink(url, config.deepLinkScheme);
    if (fromUrl) return fromUrl;
  }
  const id = typeof data.job_id === 'string' ? data.job_id : null;
  return id && JOB_ID.test(id) ? id : null;
}

export function useNotificationRouting(): void {
  const response = Notifications.useLastNotificationResponse();
  const navigationReady = Boolean(useRootNavigationState()?.key);
  const handled = useRef<unknown>(null);
  useEffect(() => {
    if (!navigationReady || !response || handled.current === response) return;
    if (response.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return;
    handled.current = response;
    const jobId = jobIdFromNotification(response.notification.request.content.data);
    if (!jobId) return;
    // The imperative router only accepts navigation after the root layout's first commit.
    const timer = setTimeout(() => router.push(`/analysis/${encodeURIComponent(jobId)}`), 0);
    return () => clearTimeout(timer);
  }, [navigationReady, response]);
}
