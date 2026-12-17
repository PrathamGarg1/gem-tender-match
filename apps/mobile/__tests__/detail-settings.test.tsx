import { within } from '@testing-library/react-native';
import { Alert } from 'react-native';
import * as WebBrowser from 'expo-web-browser';
import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import type { TenderDetail } from '@onbusiness/api-client';
import { config } from '../src/config';
import { requirementText } from '../src/components/RecommendationCard';
import { jobIdFromNotification } from '../src/notifications';
import {
  JOB_ID,
  JOB_TOKEN,
  bid,
  installApi,
  jobState,
  notificationState,
  resetDevice,
  secureStore,
  storeJob,
  summary,
} from './helpers';

beforeEach(() => {
  resetDevice();
});

it('keeps the relaxation scope and numeric units visible on shortlists and details', () => {
  const field = {
    label: 'Requirement',
    value: 'Yes',
    evidence_ids: ['E1'],
    status: 'found' as const,
  };
  expect(
    requirementText({ ...field, key: 'mse_relaxation_experience', normalized: 'complete' }),
  ).toBe('Full relaxation (experience)');
  expect(
    requirementText({ ...field, key: 'startup_relaxation_turnover', normalized: 'partial' }),
  ).toBe('Partial relaxation (turnover)');
  expect(
    requirementText({ ...field, key: 'epbg_duration_months', normalized: 8, unit: 'months' }),
  ).toBe('8 months');
  expect(
    requirementText({ ...field, key: 'min_turnover_lakh', normalized: 0.5, unit: 'lakh' }),
  ).toBe('₹0.5 lakh');
});

function detail(overrides: Partial<TenderDetail> = {}): TenderDetail {
  return {
    summary: { ...summary(1), read_status: 'incomplete' },
    main_pdf_url: 'https://bidplus.gem.gov.in/showbidDocument/9001',
    read_status: 'incomplete',
    checked_at: '2026-12-12T04:30:00Z',
    items: [
      { name: 'RO plant 500 LPH', quantity: 2, unit: 'Nos', evidence_ids: ['E3'], source: 'model' },
    ],
    boq_rows: [],
    places: [{ city: 'Nagpur', state: 'Maharashtra', pincode: '440001', evidence_ids: ['E4'] }],
    requirements: [
      {
        key: 'emd_amount',
        label: 'EMD amount',
        value: '50000',
        normalized: 50000,
        unit: 'INR',
        status: 'found',
        evidence_ids: ['E1'],
      },
      {
        key: 'mse_relaxation',
        label: 'MSE relaxation',
        value: 'Yes | Partial',
        normalized: 'partial',
        status: 'found',
        evidence_ids: ['E2'],
      },
    ],
    special: [
      {
        point: 'Bidder must have a service centre in Nagpur.',
        severity: 'rejection_risk',
        evidence_ids: ['E5'],
      },
    ],
    evidence: [
      {
        evidence_id: 'E1',
        file_id: 'main',
        file_name: null,
        file_type: 'pdf',
        source_url: 'https://bidplus.gem.gov.in/showbidDocument/9001',
        page: 1,
        line_no: 1,
        text: 'EMD Amount 50000',
        ocr: false,
      },
      {
        evidence_id: 'E2',
        file_id: 'main',
        file_name: null,
        file_type: 'pdf',
        source_url: 'https://bidplus.gem.gov.in/showbidDocument/9001',
        page: 1,
        line_no: 2,
        text: 'MSE Exemption for Years of Experience and Turnover Yes | Partial',
        ocr: false,
      },
      {
        evidence_id: 'E3',
        file_id: 'a1',
        file_name: 'specs.pdf',
        file_type: 'pdf',
        source_url: 'https://bidplus.gem.gov.in/resources/upload/specs.pdf',
        page: 4,
        line_no: 3,
        text: 'RO plant 500 LPH qty 2 Nos',
        ocr: true,
      },
    ],
    attachments: [
      {
        file_id: 'main',
        role: 'main',
        file_name: null,
        file_type: 'pdf',
        original_url: 'https://bidplus.gem.gov.in/showbidDocument/9001',
        page_count: 6,
        ocr_page_count: 0,
        ocr_failed_count: 0,
        read_status: 'extracted',
        error_code: null,
      },
      {
        file_id: 'a2',
        role: 'attachment',
        file_name: 'drawing.pdf',
        file_type: 'pdf',
        original_url: 'https://bidplus.gem.gov.in/resources/upload/drawing.pdf',
        page_count: 3,
        ocr_page_count: 3,
        ocr_failed_count: 1,
        read_status: 'ocr_incomplete',
        error_code: null,
      },
    ],
    flags: {
      ocr_incomplete: true,
      source_incomplete: false,
      model_incomplete: false,
      model_input_truncated: false,
      items_truncated: false,
      places_truncated: false,
      stale: false,
    },
    conflicts: [],
    warnings: [],
    ...overrides,
  };
}

describe('tender detail', () => {
  it('shows separate item lists when the schedule splits the same order differently', async () => {
    const api = installApi();
    api.tender.mockResolvedValue(
      detail({
        conflicts: [
          { field: 'Item breakdown', evidence_ids: ['E3'], values: ['1 line', '2 lines'] },
        ],
        boq_rows: ['Unit A', 'Unit B'].map((name) => ({
          name,
          quantity: 1,
          unit: 'Nos',
          evidence_ids: ['E3'],
          source: 'boq' as const,
        })),
      }),
    );
    await renderRouter('./app', { initialUrl: '/tender/' + encodeURIComponent(bid(1)) });
    expect(await screen.findByText('Check item quantities')).toBeTruthy();
    expect(screen.getByText('Bill of quantities')).toBeTruthy();
    expect(screen.getByText('Document items')).toBeTruthy();
    expect(screen.getByText(/Unit A · 1 Nos/)).toBeTruthy();
    expect(screen.getByText(/RO plant 500 LPH · 2 Nos/)).toBeTruthy();
  });

  it('distinguishes the auction deadline and displays each schedule deposit separately', async () => {
    const api = installApi();
    const auction = 'GEM/2030/R/700001';
    api.tender.mockResolvedValue(
      detail({
        summary: { ...summary(1), bid_number: auction },
        conflicts: [
          {
            field: 'Closing time',
            evidence_ids: ['E2'],
            values: ['15 Jan 2030 on GeM', '12 Jan 2030 in the PDF'],
          },
        ],
        requirements: [121300, 143550].map((amount, i) => ({
          key: 'emd_schedule_' + (i + 1),
          label: 'EMD for schedule ' + (i + 1),
          value: String(amount),
          normalized: amount,
          unit: 'INR',
          status: 'found' as const,
          evidence_ids: ['E1'],
        })),
      }),
    );
    await renderRouter('./app', { initialUrl: '/tender/' + encodeURIComponent(auction) });
    expect(await screen.findByText('Reverse auction')).toBeTruthy();
    expect(screen.queryByText('Sources disagree')).toBeNull();
    expect(screen.getByText(/auction and original bid have separate closing times/)).toBeTruthy();
    expect(screen.getByText('EMD for schedule 1')).toBeTruthy();
    expect(screen.getByText('₹1,21,300')).toBeTruthy();
    expect(screen.getByText('EMD for schedule 2')).toBeTruthy();
    expect(screen.getByText('₹1,43,550')).toBeTruthy();
  });

  it('keeps an earlier revision out of current terms and contact details', async () => {
    const api = installApi();
    const previous = detail();
    api.tender.mockResolvedValue({
      ...previous,
      read_status: 'not_read',
      flags: { ...previous.flags, stale: true },
    });
    await renderRouter('./app', { initialUrl: '/tender/' + encodeURIComponent(bid(1)) });
    expect(await screen.findByText('Earlier bid version')).toBeTruthy();
    expect(screen.queryByText('EMD ₹50,000')).toBeNull();
    expect(screen.queryByText('Partial relaxation')).toBeNull();
    expect(screen.queryByText(/Nagpur/)).toBeNull();
    await fireEvent.press(screen.getByLabelText('View earlier details'));
    expect(screen.getByText('Partial relaxation')).toBeTruthy();
  });

  it('shows labelled facts, quiet file metadata and exact evidence with file and page', async () => {
    const api = installApi();
    api.tender.mockResolvedValue(detail());
    await renderRouter('./app', { initialUrl: `/tender/${encodeURIComponent(bid(1))}` });
    expect(await screen.findByText('Closes 15 Jan 2030, 03:00 pm IST')).toBeTruthy();
    expect(api.tender).toHaveBeenCalledWith(bid(1));
    expect(screen.getByText('EMD ₹50,000')).toBeTruthy();
    expect(screen.getByText('Partial relaxation')).toBeTruthy();
    expect(
      screen.queryByText('Some scanned pages could not be read. Facts on those pages are missing.'),
    ).toBeNull();
    expect(screen.getByText('Rejection risk')).toBeTruthy();
    expect(screen.getByText('PDF · 3 pages · 3 read by OCR')).toBeTruthy();

    expect(screen.queryByText('RO plant 500 LPH qty 2 Nos')).toBeNull();
    await fireEvent.press(screen.getByLabelText('Jump to Items'));
    await fireEvent.press(
      within(screen.getByTestId('detail-items')).getByLabelText('Show source (1)'),
    );
    expect(screen.getByText('RO plant 500 LPH qty 2 Nos')).toBeTruthy();
    expect(screen.getByText('specs.pdf · page 4 · read by OCR')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('Open original file'));
    expect(WebBrowser.openBrowserAsync).toHaveBeenCalledWith(
      'https://bidplus.gem.gov.in/resources/upload/specs.pdf',
    );
  });

  it('shows the listing summary for an unread tender', async () => {
    const api = installApi();
    api.tender.mockResolvedValue(
      detail({
        read_status: 'not_read',
        items: [],
        places: [],
        requirements: [],
        special: [],
        evidence: [],
        attachments: [],
        checked_at: null,
        flags: { ...detail().flags, ocr_incomplete: false },
      }),
    );
    await renderRouter('./app', { initialUrl: `/tender/${encodeURIComponent(bid(1))}` });
    await fireEvent.press(await screen.findByTestId('check-one'));
    expect(await screen.findByText('Does this tender fit?')).toBeTruthy();
    expect(screen.getByLabelText('Check this tender')).toBeTruthy();
    expect(api.search).not.toHaveBeenCalled();
  });
});

describe('deep links and notifications', () => {
  it('opens the analysis screen from the onbusinessgem://analysis/{job_id} link', async () => {
    const api = installApi();
    await storeJob();
    api.job.mockResolvedValue(jobState('processing', 10, 2));
    const router = await renderRouter('./app', { initialUrl: `/analysis/${JOB_ID}` });
    expect(router.getSegments()).toEqual(['analysis', '[jobId]']);
    expect(await screen.findByTestId('progress-title')).toBeTruthy();
  });

  it('routes a notification tap to the job using only job_id from the payload', async () => {
    const api = installApi();
    await storeJob();
    api.job.mockResolvedValue(jobState('processing', 10, 2));
    notificationState().lastResponse = {
      actionIdentifier: 'expo.modules.notifications.actions.DEFAULT',
      notification: {
        request: {
          content: { data: { job_id: JOB_ID, url: `onbusinessgem://analysis/${JOB_ID}` } },
        },
      },
    };
    const router = await renderRouter('./app', { initialUrl: '/' });
    await waitFor(() => expect(router.getPathname()).toBe(`/analysis/${JOB_ID}`));
  });

  it('rejects malformed notification payloads', () => {
    expect(jobIdFromNotification({ job_id: '../../settings' })).toBeNull();
    expect(jobIdFromNotification({ url: 'https://evil.example/analysis/abc' })).toBeNull();
    expect(jobIdFromNotification(null)).toBeNull();
    expect(jobIdFromNotification({ url: `onbusinessgem://analysis/${JOB_ID}` })).toBe(JOB_ID);
  });
});

describe('settings and privacy', () => {
  it('explains denied notifications and offers the phone settings', async () => {
    installApi();
    notificationState().permission = 'denied';
    await renderRouter('./app', { initialUrl: '/settings' });
    expect(await screen.findByTestId('notification-state')).toHaveTextContent(/^Off\./);
    expect(screen.getByLabelText('Open phone settings')).toBeTruthy();
    expect(screen.getByTestId('app-version')).toHaveTextContent(/Not affiliated with GeM/);
  });

  it('says notifications are unavailable when the build has no push configuration', async () => {
    installApi();
    notificationState().permission = 'denied';
    config.pushAvailable = false;
    try {
      await renderRouter('./app', { initialUrl: '/settings' });
      expect(await screen.findByTestId('notification-state')).toHaveTextContent(
        /^Not available in this version/,
      );
      expect(screen.queryByLabelText('Open phone settings')).toBeNull();
    } finally {
      config.pushAvailable = true;
    }
  });

  it('stops notifications by removing the server registration', async () => {
    const api = installApi();
    await storeJob();
    notificationState().permission = 'granted';
    secureStore().set('push.v1', JSON.stringify({ jobIds: [JOB_ID], platform: 'android' }));
    await renderRouter('./app', { initialUrl: '/settings' });
    await fireEvent.press(await screen.findByTestId('revoke-notifications'));
    await waitFor(() => expect(screen.queryByTestId('revoke-notifications')).toBeNull());
    expect(api.unregisterNotification).toHaveBeenCalledWith(JOB_ID, JOB_TOKEN);
    expect(secureStore().has('push.v1')).toBe(false);
    expect(secureStore().has(`job.${JOB_ID}`)).toBe(true);
  });

  it('deletes searches, preferences, job tokens and push records from the device', async () => {
    const api = installApi();
    await storeJob();
    secureStore().set('prefs.v1', '{"capabilities":"x"}');
    secureStore().set('recent.v1', '["RO"]');
    secureStore().set('push.v1', JSON.stringify({ jobIds: [JOB_ID], platform: 'android' }));
    const alert = jest.spyOn(Alert, 'alert').mockImplementation((_t, _m, buttons) => {
      buttons?.find((b) => b.style === 'destructive')?.onPress?.();
    });
    await renderRouter('./app', { initialUrl: '/settings' });
    await fireEvent.press(await screen.findByTestId('delete-data'));
    expect(await screen.findByTestId('deleted')).toBeTruthy();
    expect([...secureStore().keys()]).toEqual([]);
    expect(api.unregisterNotification).toHaveBeenCalledWith(JOB_ID, JOB_TOKEN);
    alert.mockRestore();
  });
});
