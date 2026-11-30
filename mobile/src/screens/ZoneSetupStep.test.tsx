import { fireEvent, render as baseRender, waitFor } from '@testing-library/react-native';

import {
  getZoneSetupOptions,
  listCalibrationProtocols,
} from '../api/client';
import type { OnboardingState } from '../api/types';
import { ZoneSetupStep } from './ZoneSetupStep';
import type { ReactElement } from 'react';
import * as SecureStore from 'expo-secure-store';
import { LanguageProvider } from '../i18n/LanguageProvider';

// Dutch is the default language; every render goes through the provider like the app does.
const render = (ui: ReactElement) => baseRender(ui, { wrapper: LanguageProvider });

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => null),
  setItemAsync: jest.fn(async () => undefined),
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'unlocked',
}));

jest.mock('../api/client', () => ({
  getZoneSetupOptions: jest.fn(),
  listCalibrationProtocols: jest.fn(),
}));

const getOptions = jest.mocked(getZoneSetupOptions);
const getProtocols = jest.mocked(listCalibrationProtocols);

const state: OnboardingState = {
  status: 'in_progress',
  current_step: 'zones',
  completed_steps: ['profile', 'heart_rate_monitor', 'timezone', 'history', 'goal'],
  current_onboarding_version: 'phase-14-onboarding-v2',
  current_ruleset_version: 'phase-13-joren-ruleset-1',
  completed_onboarding_version: null,
  completed_ruleset_version: null,
  upgrade_required: false,
  missing_upgrade_steps: [],
  profile: null,
  training_history: [],
  primary_goal: null,
  required_disciplines: ['run'],
  zones: [],
  discipline_setups: [],
  can_complete: false,
  initial_plan_request_id: null,
  onboarding_revision: 0,
};

describe('ZoneSetupStep', () => {
  beforeEach(() => {
    jest.mocked(SecureStore.getItemAsync).mockResolvedValue(null);
    getOptions.mockResolvedValue([
      {
        setup_route: 'known_values',
        label: 'Bekende waarden',
        creates_threshold: false,
        creates_zones: true,
        requires_athlete_confirmation: true,
        activation_behavior: 'calculated_result_stays_pending',
      },
      {
        setup_route: 'calibration_week',
        label: 'Rustig kalibreren',
        creates_threshold: true,
        creates_zones: true,
        requires_athlete_confirmation: true,
        activation_behavior: 'calculated_result_stays_pending',
      },
    ]);
    getProtocols.mockResolvedValue([
      {
        protocol_id: 'start23_week1_run_calibration_v1',
        discipline: 'run',
        protocol_type: 'submaximal_calibration',
        version: 1,
        review_status: 'approved_active',
        result_status_on_success: 'threshold_estimated',
        guidance_modes: ['heart_rate'],
        required_observation_type: 'average_heart_rate_and_rpe',
        calculated_result: 'threshold_and_zone_profiles',
        pending_zone_lifecycle: 'confirmation_creates_pending_proposal',
        segments: [],
      },
    ]);
  });

  test('renders only current run routes and submits pending calibration intent', async () => {
    const onSave = jest.fn(async () => undefined);
    const screen = await render(
      <ZoneSetupStep
        accessToken="athlete-token"
        onSave={onSave}
        saving={false}
        state={state}
      />,
    );

    await screen.findByText('Rustig kalibreren');
    expect(screen.queryByText('Maximale veldtest')).toBeNull();
    expect(getOptions).toHaveBeenCalledWith('athlete-token', 'run');
    expect(getProtocols).toHaveBeenCalledWith('athlete-token', 'run');

    await fireEvent.press(
      screen.getByRole('radio', { name: /Rustig kalibreren/ }),
    );
    expect(
      screen.getByText(/bepaalt je drempel en vijf zones/),
    ).toBeTruthy();
    await fireEvent.press(
      screen.getByRole('button', { name: 'Week-1-kalibratie kiezen' }),
    );

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith('run', {
        setup_route: 'calibration_week',
        guidance_mode: 'heart_rate',
      }),
    );
  });

  test.each([
    // The unit sits inside the field, so the field name carries it too.
    ['run', 'Drempelhartslag lopen (LTHR), bpm', '171', 'run_lthr_bpm', 'heart_rate'],
    ['bike', 'FTP, watt', '245', 'bike_ftp_watts', 'power'],
    ['swim', 'CSS, sec/100 m', '105', 'swim_css_seconds_per_100m', 'pace'],
  ] as const)(
    '%s known-values route explains the required threshold and saves a valid value',
    async (discipline, fieldLabel, value, metricKind, guidanceMode) => {
      const onSave = jest.fn(async () => undefined);
      const screen = await render(
        <ZoneSetupStep
          accessToken="athlete-token"
          disciplineOverride={discipline}
          onSave={onSave}
          saving={false}
          state={{ ...state, required_disciplines: [discipline] }}
        />,
      );

      await screen.findByText('Bekende waarden');
      await fireEvent.press(
        screen.getByRole('radio', { name: /Bekende waarden/ }),
      );
      await fireEvent.press(
        screen.getByRole('button', { name: 'Bekende waarden bewaren' }),
      );

      expect(onSave).not.toHaveBeenCalled();
      expect(
        screen.getByText(/Vul minstens één bekende drempelwaarde in/),
      ).toBeTruthy();
      expect(
        screen.getByLabelText(fieldLabel).props['aria-invalid'],
      ).toBe(true);
      // Athletes rarely know the term LTHR, so the run field explains it.
      expect(screen.queryByText(/LTHR is je lactaatdrempelhartslag/) !== null).toBe(discipline === 'run');

      await fireEvent.changeText(screen.getByLabelText(fieldLabel), value);
      await fireEvent.press(
        screen.getByRole('button', { name: 'Bekende waarden bewaren' }),
      );

      await waitFor(() =>
        expect(onSave).toHaveBeenCalledWith(discipline, {
          setup_route: 'known_values',
          guidance_mode: guidanceMode,
          source_quality: 'athlete_entered',
          thresholds: [{ metric_kind: metricKind, value }],
          zone_profiles: [],
        }),
      );
    },
  );
});

  test('known run threshold pace accepts min/km and submits canonical seconds/km', async () => {
    const onSave = jest.fn(async () => undefined);
    const screen = await render(
      <ZoneSetupStep accessToken="athlete-token" onSave={onSave}
        saving={false} state={state} />,
    );
    await fireEvent.press(screen.getByRole('radio', { name: /Bekende waarden/ }));
    await fireEvent.changeText(screen.getByLabelText('Drempeltempo, min/km'), '5:00');
    await fireEvent.press(screen.getByRole('button', { name: 'Bekende waarden bewaren' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith('run', expect.objectContaining({
      thresholds: [{ metric_kind: 'run_threshold_pace_seconds_per_km', value: '300' }],
    })));
  });

// Tester feedback 2026-11-30: athletes type ranges like 80-90, 91-100 and got a
// pace error for heart-rate zones. The shared edge is now typed once.
test('heart-rate zone boundaries fill each lower limit from the previous upper limit', async () => {
  const onSave = jest.fn(async () => undefined);
  const screen = await render(
    <ZoneSetupStep accessToken="athlete-token" onSave={onSave} saving={false} state={state} />,
  );
  await fireEvent.press(await screen.findByRole('radio', { name: /Bekende waarden/ }));
  await fireEvent.changeText(screen.getByLabelText('Drempelhartslag lopen (LTHR), bpm'), '165');
  await fireEvent.press(screen.getByRole('checkbox', { name: /Ik ken ook vijf zonegrenzen/ }));
  await fireEvent.changeText(screen.getByLabelText('Z1 Onder'), '80');
  for (const [zone, upper] of [[1, '130'], [2, '145'], [3, '160'], [4, '175'], [5, '200']] as const) {
    await fireEvent.changeText(screen.getByLabelText(`Z${zone} Boven`), upper);
  }
  // Lower limits from Z2 are read-only copies of the previous upper limit.
  expect(screen.getByLabelText('Z2 Onder: 130')).toBeTruthy();
  expect(screen.getByLabelText('Z5 Onder: 175')).toBeTruthy();
  expect(screen.queryByText(/Tempo|seconden/)).toBeNull();

  await fireEvent.press(screen.getByRole('button', { name: 'Bekende waarden bewaren' }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith('run', expect.objectContaining({
    zone_profiles: [{
      metric_kind: 'run_lthr_bpm',
      boundaries: [
        { zone_number: 1, lower_value: '80', upper_value: '130' },
        { zone_number: 2, lower_value: '130', upper_value: '145' },
        { zone_number: 3, lower_value: '145', upper_value: '160' },
        { zone_number: 4, lower_value: '160', upper_value: '175' },
        { zone_number: 5, lower_value: '175', upper_value: '200' },
      ],
    }],
  })));
});

test('heart-rate zone boundaries explain an inverted zone without mentioning pace', async () => {
  const onSave = jest.fn(async () => undefined);
  const screen = await render(
    <ZoneSetupStep accessToken="athlete-token" onSave={onSave} saving={false} state={state} />,
  );
  await fireEvent.press(await screen.findByRole('radio', { name: /Bekende waarden/ }));
  await fireEvent.changeText(screen.getByLabelText('Drempelhartslag lopen (LTHR), bpm'), '165');
  await fireEvent.press(screen.getByRole('checkbox', { name: /Ik ken ook vijf zonegrenzen/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Bekende waarden bewaren' }));
  expect(screen.getByText('Vul alle zonegrenzen in.')).toBeTruthy();

  await fireEvent.changeText(screen.getByLabelText('Z1 Onder'), '80');
  for (const [zone, upper] of [[1, '130'], [2, '120'], [3, '160'], [4, '175'], [5, '200']] as const) {
    await fireEvent.changeText(screen.getByLabelText(`Z${zone} Boven`), upper);
  }
  await fireEvent.press(screen.getByRole('button', { name: 'Bekende waarden bewaren' }));
  expect(screen.getByText('Elke bovengrens moet hoger zijn dan de ondergrens van dezelfde zone.')).toBeTruthy();
  expect(onSave).not.toHaveBeenCalled();
});

test('pace zone boundaries mirror each lower limit into the next upper limit', async () => {
  const onSave = jest.fn(async () => undefined);
  const screen = await render(
    <ZoneSetupStep accessToken="athlete-token" onSave={onSave} saving={false} state={state} />,
  );
  await fireEvent.press(await screen.findByRole('radio', { name: /Bekende waarden/ }));
  await fireEvent.changeText(screen.getByLabelText('Drempeltempo, min/km'), '5:00');
  await fireEvent.press(screen.getByRole('checkbox', { name: /Ik ken ook vijf zonegrenzen/ }));
  await fireEvent.changeText(screen.getByLabelText('Z1 Boven'), '7:00');
  for (const [zone, lower] of [[1, '6:00'], [2, '5:30'], [3, '5:00'], [4, '4:40'], [5, '4:00']] as const) {
    await fireEvent.changeText(screen.getByLabelText(`Z${zone} Onder`), lower);
  }
  expect(screen.getByLabelText('Z2 Boven: 6:00')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Bekende waarden bewaren' }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith('run', expect.objectContaining({
    zone_profiles: [{
      metric_kind: 'run_threshold_pace_seconds_per_km',
      boundaries: [
        { zone_number: 1, lower_value: '360', upper_value: '420' },
        { zone_number: 2, lower_value: '330', upper_value: '360' },
        { zone_number: 3, lower_value: '300', upper_value: '330' },
        { zone_number: 4, lower_value: '280', upper_value: '300' },
        { zone_number: 5, lower_value: '240', upper_value: '280' },
      ],
    }],
  })));
});

test('known-values route is shown in English when the athlete chose English', async () => {
  jest.mocked(SecureStore.getItemAsync).mockResolvedValue('en');
  const screen = await render(
    <ZoneSetupStep
      accessToken="athlete-token"
      onSave={jest.fn(async () => undefined)}
      saving={false}
      state={{ ...state, required_disciplines: ['bike'] }}
    />,
  );

  expect(await screen.findByText('Set up for cycling')).toBeTruthy();
  // Route labels come from the server and stay as delivered.
  await fireEvent.press(screen.getByRole('radio', { name: /Bekende waarden/ }));
  expect(screen.getByText('Known values')).toBeTruthy();
  expect(screen.getByText('Measured by doctor/lab')).toBeTruthy();
  expect(screen.getByLabelText('Bike threshold heart rate, bpm')).toBeTruthy();
  expect(screen.getByLabelText('Source of the value').props.accessibilityRole).toBe('radiogroup');
  await fireEvent.press(screen.getByRole('button', { name: 'Save known values' }));
  expect(screen.getByText('Enter at least one known threshold value before saving.')).toBeTruthy();
  expect(screen.getAllByText('Enter at least FTP or Bike threshold heart rate.').length).toBeGreaterThan(0);
});
