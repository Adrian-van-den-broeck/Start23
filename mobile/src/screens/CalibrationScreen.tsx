import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  StyleSheet,
  View,
} from 'react-native';
import { FormScrollView } from '../components/FormScrollView';
import { SafeAreaView } from 'react-native-safe-area-context';

import {
  approveZoneProposal,
  confirmCalibrationThreshold,
  createActivity,
  evaluateCalibration,
  getCalibrationStatus,
  getOnboarding,
  listCalibrationProtocols,
  rejectCalibrationThreshold,
  saveCalibrationObservation,
  submitActivityRpe,
} from '../api/client';
import type {
  CalibrationEvaluation,
  CalibrationObservationInput,
  CalibrationProtocol,
  CalibrationProtocolSegment,
  Discipline,
  DisciplineSetup,
  GuidanceMode,
  SwimRepetition,
  ThresholdDecision,
  ZoneMetricKind,
} from '../api/types';
import { ZoneField as FormField } from '../ui-v2/components/ZoneField';
import { boundarySourceLabel, codeLabel, protocolLabels, versionLabel, ZoneTable, zoneValue } from '../ui-v2/components/ZoneVisuals';
import { parseRunPace } from '../lib/runPace';
import { colors, layout, radius, space } from '../ui-v2/tokens';
import { Text } from '../ui-v2/primitives/Text';
import { Button } from '../ui-v2/primitives/Button';
import { DurationPicker } from '../components/DurationPicker';
import { DayTimePicker } from '../components/DayTimePicker';
import { RpeSelect } from '../ui-v2/components/RpeSelect';
import { ChoiceRow } from '../ui-v2/primitives/ChoiceRow';
import { ToggleChip } from '../ui-v2/primitives/ToggleChip';
import { Icon } from '../ui-v2/primitives/Icon';
import { IconTile } from '../ui-v2/primitives/IconTile';
import { studioPresentation } from '../ui-v3/presentation';
import { ChoiceChips, Heading, Panel, screenGap, Tag } from '../ui-v3/screens/support';
import { isVerificationBuild } from '../ui-v3/screens/verificationBuild';
import { BrandedFormHeader } from '../ui-v2/components/FormComposition';
import { Notice } from '../ui-v2/primitives/Notice';
import { type TranslationKey, useLanguage } from '../i18n/LanguageProvider';
import { translate } from '../i18n/runtime';

type Props = {
  accessToken: string;
  /** Discipline whose calibration the athlete just chose; opens on its tab. */
  initialDiscipline?: Discipline;
  onBack: () => void;
  onSignOut: () => Promise<void>;
};

type Stage = 'feedback' | 'result';

type SegmentDraft = {
  included: boolean;
  completed: boolean;
  interrupted: boolean;
  blockRpe: string;
  averageHeartRate: string;
  endingHeartRate: string;
  last20HeartRate: string;
  averagePower: string;
  last20Power: string;
  averagePace: string;
  elapsedTime: string;
  completenessPercent: string;
  steadyExecution: 'yes' | 'mostly' | 'no';
  stableSegment: boolean;
  calibratedPowerSource: boolean;
  repetitionTimes: string;
  repetitionRests: string;
};

type Translate = ReturnType<typeof useLanguage>['t'];

const disciplineLabels: Record<Discipline, TranslationKey> = {
  swim: 'calibration.discipline.swim',
  bike: 'calibration.discipline.bike',
  run: 'calibration.discipline.run',
};

const purposeLabels: Partial<Record<string, TranslationKey>> = {
  prepare: 'calibration.purpose.prepare',
  valid_test_segment: 'calibration.purpose.validTestSegment',
  recovery: 'calibration.purpose.recovery',
  recovery_between_tests: 'calibration.purpose.recoveryBetweenTests',
  calibration_observation: 'calibration.purpose.calibrationObservation',
  optional_calibration_observation: 'calibration.purpose.optionalCalibrationObservation',
  threshold_calibration_observation: 'calibration.purpose.thresholdCalibrationObservation',
};

const guidanceLabels: Record<GuidanceMode, TranslationKey> = {
  power: 'calibration.guidance.power',
  heart_rate: 'calibration.guidance.heartRate',
  combined: 'calibration.guidance.combined',
  pace: 'calibration.guidance.pace',
  rpe_only: 'calibration.guidance.rpeOnly',
};

const metricLabels: Record<ZoneMetricKind, TranslationKey> = {
  swim_css_seconds_per_100m: 'calibration.metric.swimCss',
  bike_ftp_watts: 'calibration.metric.bikeFtp',
  bike_threshold_heart_rate_bpm: 'calibration.metric.bikeThresholdHr',
  run_threshold_pace_seconds_per_km: 'calibration.metric.runThresholdPace',
  run_lthr_bpm: 'calibration.metric.runLthr',
};

const resultLabels: Record<CalibrationEvaluation['status'], TranslationKey> = {
  insufficient_data: 'calibration.result.insufficientData',
  insufficient_protocol: 'calibration.result.insufficientProtocol',
  rpe_only: 'calibration.result.rpeOnly',
  provisionally_calibrated: 'calibration.result.provisionallyCalibrated',
  threshold_estimated: 'calibration.result.thresholdEstimated',
};

const reasonLabels: Partial<Record<string, TranslationKey>> = {
  calculated_threshold_unusually_low: 'calibration.reason.thresholdUnusuallyLow',
  zone_profile_pending_athlete_confirmation: 'calibration.reason.zonePendingConfirmation',
  threshold_not_permitted_from_submaximal_calibration:
    'calibration.reason.thresholdNotPermittedSubmaximal',
  sensor_data_missing: 'calibration.reason.sensorDataMissing',
  missing_session_rpe: 'calibration.reason.missingSessionRpe',
  missing_block_rpe: 'calibration.reason.missingBlockRpe',
  sensor_quality_insufficient: 'calibration.reason.sensorQualityInsufficient',
  required_segment_missing: 'calibration.reason.requiredSegmentMissing',
  test_segment_incomplete: 'calibration.reason.testSegmentIncomplete',
  interrupted: 'calibration.reason.interrupted',
  pace_rounding_rule_not_approved: 'calibration.reason.paceRoundingNotApproved',
  calibration_observation_incomplete: 'calibration.reason.observationIncomplete',
  unstable_execution: 'calibration.reason.unstableExecution',
  threshold_not_above_zone_2: 'calibration.reason.thresholdNotAboveZone2',
  test_time_missing: 'calibration.reason.testTimeMissing',
  pace_relationship_invalid: 'calibration.reason.paceRelationshipInvalid',
  effort_below_protocol: 'calibration.reason.effortBelowProtocol',
};

const confidenceLabels: Partial<Record<string, TranslationKey>> = {
  not_assessed: 'calibration.confidenceLevel.not_assessed',
  low: 'calibration.confidenceLevel.low',
  medium: 'calibration.confidenceLevel.medium',
};

const zoneStateLabels: Partial<Record<string, TranslationKey>> = {
  unknown: 'calibration.zoneState.unknown',
  provisionally_calibrated: 'calibration.zoneState.provisionally_calibrated',
  pending_protocol: 'calibration.zoneState.pending_protocol',
  pending_athlete_confirmation: 'calibration.zoneState.pending_athlete_confirmation',
};

// How a block is named in messages: its place in the protocol and its purpose, never its id.
function blockName(t: Translate, segment: CalibrationProtocolSegment): string {
  return t('calibration.blockName', {
    order: segment.order,
    purpose: codeLabel(t, purposeLabels, segment.purpose, 'calibration.purpose.other'),
  });
}

function newIdempotencyKey(): string {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (value) => {
    const random = Math.floor(Math.random() * 16);
    const digit = value === 'x' ? random : (random & 0x3) | 0x8;
    return digit.toString(16);
  });
}

function initialDraft(segment: CalibrationProtocolSegment): SegmentDraft {
  return {
    included: !segment.optional,
    completed: true,
    interrupted: false,
    blockRpe: '',
    averageHeartRate: '',
    endingHeartRate: '',
    last20HeartRate: '',
    averagePower: '',
    last20Power: '',
    averagePace: '',
    elapsedTime: '',
    completenessPercent: '100',
    steadyExecution: 'yes',
    stableSegment: false,
    calibratedPowerSource: false,
    repetitionTimes: '',
    repetitionRests: '0, 0, 0, 0',
  };
}

function protocolDurationMinutes(protocol: CalibrationProtocol): string {
  if (protocol.segments.some((segment) => segment.duration_seconds === null)) {
    return '';
  }
  const seconds = protocol.segments.reduce(
    (total, segment) => total + (segment.duration_seconds ?? 0),
    0,
  );
  return seconds > 0 ? String(seconds / 60) : '';
}

function protocolDistance(protocol: CalibrationProtocol): number | undefined {
  const meters = protocol.segments.reduce(
    (total, segment) => total + (segment.distance_meters ?? 0),
    0,
  );
  return meters > 0 ? meters : undefined;
}

function parseRpe(t: Translate, value: string, label: string): number {
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < 1 || parsed > 10) {
    throw new Error(t('calibration.error.rpeRange', { label }));
  }
  return parsed;
}

function parsePositive(t: Translate, value: string, label: string): string {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed <= 0) {
    throw new Error(t('calibration.error.positive', { label }));
  }
  return String(parsed);
}

function parseRunPaceRequired(t: Translate, value: string): string {
  const seconds = parseRunPace(value);
  if (seconds === null) throw new Error(t('calibration.error.runPace'));
  return String(seconds);
}

function parseCompleteness(t: Translate, value: string): string {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0 || parsed > 100) {
    throw new Error(t('calibration.error.completeness'));
  }
  return String(parsed / 100);
}

function parseCsvNumbers(
  t: Translate,
  value: string,
  label: string,
  allowZero: boolean,
): number[] {
  const parts = value.split(',');
  const values = parts.map((part) => Number(part.trim()));
  if (
    parts.length !== 4 ||
    values.some(
      (part) => !Number.isFinite(part) || (allowZero ? part < 0 : part <= 0),
    )
  ) {
    throw new Error(t('calibration.error.fourValues', { label }));
  }
  return values;
}

function Toggle({
  checked,
  label,
  onPress,
}: {
  checked: boolean;
  label: string;
  onPress: () => void;
}) {
  return <ChoiceRow mode="checkbox" label={label} selected={checked} onPress={onPress} />;
}

function secondsOrNull(value: string): number | null {
  return value.trim() === '' ? null : Math.round(Number(value));
}

// Four swim times as touch pickers. The draft keeps its comma-separated
// form, so validation and submission are unchanged.
function FourTimes({ label, itemLabel, value, maxMinutes, onChange }: {
  label: string; itemLabel: (n: number) => string; value: string; maxMinutes: number;
  onChange: (value: string) => void;
}) {
  const parts = Array.from({ length: 4 }, (_, index) => value.split(',')[index]?.trim() ?? '');
  return <View style={styles.fourTimes}>
    <Text variant="label">{label}</Text>
    <View style={styles.timeGrid}>
      {parts.map((part, index) => <View key={index} style={styles.timeCell}>
        <DurationPicker clearable={false} icon={false} label={itemLabel(index + 1)} maxMinutes={maxMinutes}
          units={['minutes', 'seconds']} valueSeconds={secondsOrNull(part)}
          onChange={(seconds) => onChange(parts.map((current, at) =>
            at === index ? (seconds === null ? '' : String(seconds)) : current).join(', '))} />
      </View>)}
    </View>
  </View>;
}

function ActionButton({
  label,
  onPress,
  disabled = false,
  secondary = false,
  loading = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  secondary?: boolean;
  loading?: boolean;
}) {
  return <Button label={label} onPress={onPress} disabled={disabled} busy={loading}
    variant={secondary ? 'outline' : 'primary'} trailingIcon={secondary ? undefined : 'forward'} />;
}

// The sustained all-out block of the v2 calibrations (20 min run, 30 min bike).
function isMaximalSegment(segment: CalibrationProtocolSegment): boolean {
  return segment.purpose === 'threshold_calibration_observation';
}

function isMainSegment(segment: CalibrationProtocolSegment): boolean {
  return segment.purpose.includes('observation') ||
    segment.purpose === 'valid_test_segment';
}

function needsSwimConditions(protocol: CalibrationProtocol): boolean {
  return protocol.discipline === 'swim';
}

function objectiveMetricsPresent(draft: SegmentDraft): boolean {
  return [
    draft.averageHeartRate,
    draft.endingHeartRate,
    draft.last20HeartRate,
    draft.averagePower,
    draft.last20Power,
    draft.averagePace,
    draft.elapsedTime,
    draft.repetitionTimes,
  ].some((value) => value.trim() !== '');
}

export function CalibrationScreen({ accessToken, initialDiscipline, onBack, onSignOut }: Props) {
  const { t, locale } = useLanguage();
  const [setups, setSetups] = useState<DisciplineSetup[]>([]);
  const [protocols, setProtocols] = useState<Record<string, CalibrationProtocol>>(
    {},
  );
  const [evaluations, setEvaluations] = useState<CalibrationEvaluation[]>([]);
  const [thresholdDecisions, setThresholdDecisions] = useState<
    ThresholdDecision[]
  >([]);
  const [selectedProtocolId, setSelectedProtocolId] = useState<string | null>(
    null,
  );
  const [stage, setStage] = useState<Stage>('feedback');
  const [drafts, setDrafts] = useState<Record<string, SegmentDraft>>({});
  const [performedAt, setPerformedAt] = useState(new Date().toISOString());
  const [timezone, setTimezone] = useState('');
  const [durationMinutes, setDurationMinutes] = useState('');
  const [sessionRpe, setSessionRpe] = useState('');
  const [swimConditionsConfirmed, setSwimConditionsConfirmed] = useState(false);
  const [activityId, setActivityId] = useState<string | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState(newIdempotencyKey);
  const [result, setResult] = useState<CalibrationEvaluation | null>(null);
  const [thresholdDecision, setThresholdDecision] =
    useState<ThresholdDecision | null>(null);
  const [zonesActivated, setZonesActivated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [status, onboarding] = await Promise.all([
      getCalibrationStatus(accessToken),
      getOnboarding(accessToken),
    ]);
    if (
      !onboarding.profile?.timezone_confirmed_at ||
      !onboarding.profile.timezone
    ) {
      throw new Error(translate('calibration.error.timezoneUnconfirmed'));
    }
    setTimezone(onboarding.profile.timezone);
    const protocolSetups = status.setups.filter((setup) => setup.protocol_id);
    const disciplineProtocols = await Promise.all(
      [...new Set(protocolSetups.map((setup) => setup.discipline))].map(
        async (discipline) => listCalibrationProtocols(accessToken, discipline),
      ),
    );
    const protocolMap: Record<string, CalibrationProtocol> = {};
    for (const protocol of disciplineProtocols.flat()) {
      protocolMap[protocol.protocol_id] = protocol;
    }
    const currentSetups = protocolSetups.filter(
      (setup) => setup.protocol_id && protocolMap[setup.protocol_id],
    );
    setSetups(currentSetups);
    setProtocols(protocolMap);
    setEvaluations(status.evaluations);
    setThresholdDecisions(status.threshold_decisions);
    setSelectedProtocolId((current) => {
      if (current && protocolMap[current]) return current;
      const chosen = currentSetups.find(
        (setup) => setup.discipline === initialDiscipline,
      );
      return (chosen ?? currentSetups[0])?.protocol_id ?? null;
    });
  }, [accessToken, initialDiscipline]);

  useEffect(() => {
    let mounted = true;
    load()
      .catch((caught: unknown) => {
        if (mounted) {
          setError(
            caught instanceof Error
              ? caught.message
              : translate('calibration.error.loadFailed'),
          );
        }
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });
    return () => {
      mounted = false;
    };
  }, [load]);

  const selectedProtocol = selectedProtocolId
    ? protocols[selectedProtocolId]
    : undefined;
  const selectedSetup = setups.find(
    (setup) => setup.protocol_id === selectedProtocolId,
  );

  // Every attempt is its own activity. Reusing the previous attempt's activity
  // would turn the new feedback into a correction of an already processed workout.
  const resetAttempt = (protocol: CalibrationProtocol) => {
    setDrafts(
      Object.fromEntries(
        protocol.segments.map((segment) => [
          segment.segment_id,
          initialDraft(segment),
        ]),
      ),
    );
    setDurationMinutes(protocolDurationMinutes(protocol));
    setSessionRpe('');
    setSwimConditionsConfirmed(false);
    setActivityId(null);
    setIdempotencyKey(newIdempotencyKey());
    setResult(null);
    setThresholdDecision(null);
    setZonesActivated(false);
    setError(null);
    setStage('feedback');
  };

  useEffect(() => {
    if (!selectedProtocol) return;
    resetAttempt(selectedProtocol);
  }, [selectedProtocolId]);

  const updateDraft = (
    segmentId: string,
    update: Partial<SegmentDraft>,
  ) => {
    setDrafts((current) => ({
      ...current,
      [segmentId]: { ...current[segmentId], ...update },
    }));
  };

  const priorResults = useMemo(
    () =>
      evaluations
        .filter((evaluation) => evaluation.protocol_id === selectedProtocolId)
        .sort((left, right) => right.created_at.localeCompare(left.created_at)),
    [evaluations, selectedProtocolId],
  );

  const openPriorResult = (evaluation: CalibrationEvaluation) => {
    const decision =
      thresholdDecisions.find(
        (candidate) => candidate.evaluation_id === evaluation.id,
      ) ?? null;
    setResult(evaluation);
    setThresholdDecision(decision);
    setZonesActivated(decision?.zone_proposal_state === 'applied');
    setStage('result');
  };

  const validateFeedback = (
    protocol: CalibrationProtocol,
  ) => {
    if (Number.isNaN(new Date(performedAt).getTime())) {
      throw new Error(t('calibration.error.invalidTimestamp'));
    }
    if (!timezone.trim()) throw new Error(t('calibration.error.timezoneMissing'));
    parsePositive(t, durationMinutes, t('calibration.field.totalDuration'));
    parseRpe(t, sessionRpe, t('calibration.field.sessionRpe'));
    if (needsSwimConditions(protocol) && !swimConditionsConfirmed) {
      throw new Error(t('calibration.error.swimConditions'));
    }
    for (const segment of protocol.segments) {
      const draft = drafts[segment.segment_id];
      if (!draft || !draft.included) continue;
      if (isMainSegment(segment)) {
        parseRpe(t, draft.blockRpe, t('calibration.field.blockRpe', { segment: blockName(t, segment) }));
      }
      if (!draft.completed) continue;
      if (
        protocol.protocol_id === 'start23_run_threshold_30min_v1' &&
        segment.segment_id === 'test_30min'
      ) {
        parseRunPaceRequired(t, draft.averagePace);
        parseCompleteness(t, draft.completenessPercent);
        if (!draft.stableSegment) {
          throw new Error(t('calibration.error.runStable'));
        }
      }
      if (
        protocol.protocol_id === 'start23_bike_ftp_30min_v1' &&
        segment.segment_id === 'test_30min'
      ) {
        parsePositive(t, draft.last20Power, t('calibration.field.last20Power'));
        parseCompleteness(t, draft.completenessPercent);
        if (!draft.stableSegment || !draft.calibratedPowerSource) {
          throw new Error(t('calibration.error.bikeStable'));
        }
      }
      if (
        protocol.protocol_id === 'start23_bike_fthr_20min_v1' &&
        segment.segment_id === 'test_20min'
      ) {
        parsePositive(t, draft.averageHeartRate, t('calibration.field.averageHeartRate'));
        parseCompleteness(t, draft.completenessPercent);
      }
      if (
        protocol.protocol_id === 'start23_swim_css_400_200_v1' &&
        ['tt_400m', 'tt_200m'].includes(segment.segment_id)
      ) {
        parsePositive(t, draft.elapsedTime, t('calibration.field.swimTestTime'));
      }
      if (
        protocol.protocol_type === 'submaximal_calibration' &&
        isMainSegment(segment)
      ) {
        if (protocol.discipline === 'swim') {
          parsePositive(t, draft.elapsedTime, t('calibration.field.swimTotalTime'));
          parseCsvNumbers(t, draft.repetitionTimes, t('calibration.field.repetitionTimes'), false);
          parseCsvNumbers(t, draft.repetitionRests, t('calibration.field.restTimes'), true);
        } else {
          parsePositive(t, draft.averageHeartRate, t('calibration.field.averageHeartRate'));
        }
      }
    }
  };

  const buildObservation = (
    protocol: CalibrationProtocol,
    setup: DisciplineSetup,
    segment: CalibrationProtocolSegment,
    draft: SegmentDraft,
    savedActivityId: string,
  ): CalibrationObservationInput => {
    const hasMetrics = objectiveMetricsPresent(draft);
    const input: CalibrationObservationInput = {
      activity_id: savedActivityId,
      protocol_id: protocol.protocol_id,
      discipline: protocol.discipline,
      segment_id: segment.segment_id,
      performed_at: new Date(performedAt).toISOString(),
      completed: draft.completed,
      interrupted: draft.interrupted,
      quality_status: hasMetrics ? 'sufficient' : 'missing',
      target_rpe: segment.target_rpe_max,
      ...(segment.duration_seconds === null
        ? {}
        : { duration_seconds: segment.duration_seconds }),
      ...(segment.distance_meters === null
        ? {}
        : { distance_meters: segment.distance_meters }),
    };
    if (isMainSegment(segment)) {
      input.reported_block_rpe = parseRpe(
        t,
        draft.blockRpe,
        t('calibration.field.blockRpe', { segment: blockName(t, segment) }),
      );
      input.steady_execution = draft.steadyExecution;
    }
    if (segment.segment_id === 'cooldown') {
      input.reported_session_rpe = parseRpe(t, sessionRpe, t('calibration.field.sessionRpe'));
    }
    if (draft.averageHeartRate) {
      input.average_heart_rate_bpm = parsePositive(
        t,
        draft.averageHeartRate,
        t('calibration.field.averageHeartRate'),
      );
    }
    if (draft.endingHeartRate) {
      input.ending_heart_rate_bpm = parsePositive(
        t,
        draft.endingHeartRate,
        t('calibration.field.endingHeartRate'),
      );
    }
    if (draft.last20HeartRate) {
      input.average_heart_rate_last_20min_bpm = parsePositive(
        t,
        draft.last20HeartRate,
        t('calibration.field.last20HeartRate'),
      );
    }
    if (draft.averagePower) {
      input.average_power_watts = parsePositive(
        t,
        draft.averagePower,
        t('calibration.field.averagePower'),
      );
    }
    if (draft.last20Power) {
      input.average_power_last_20min_watts = parsePositive(
        t,
        draft.last20Power,
        t('calibration.field.last20Power'),
      );
    }
    if (draft.averagePace) {
      input.average_pace_seconds_per_km = parseRunPaceRequired(t, draft.averagePace);
    }
    if (draft.elapsedTime) {
      input.elapsed_time_seconds = parsePositive(
        t,
        draft.elapsedTime,
        t('calibration.field.elapsedTime'),
      );
    }
    if (hasMetrics && draft.completenessPercent) {
      input.data_completeness = parseCompleteness(t, draft.completenessPercent);
    }
    if (draft.stableSegment) input.stable_segment = true;
    if (draft.calibratedPowerSource) input.power_source_calibrated = true;
    if (protocol.discipline === 'swim') {
      input.pool_length_meters = setup.pool_length_meters ?? 25;
      input.stroke = 'freestyle';
      input.equipment = 'none';
      if (
        protocol.protocol_type === 'submaximal_calibration' &&
        isMainSegment(segment)
      ) {
        const times = parseCsvNumbers(
          t,
          draft.repetitionTimes,
          t('calibration.field.repetitionTimes'),
          false,
        );
        const rests = parseCsvNumbers(
          t,
          draft.repetitionRests,
          t('calibration.field.restTimes'),
          true,
        );
        const repetitionDistance = segment.segment_id.startsWith('4x200')
          ? 200
          : 100;
        input.repetitions = times.map<SwimRepetition>((time, index) => ({
          distance_meters: repetitionDistance,
          elapsed_time_seconds: String(time),
          rest_time_seconds: Math.round(rests[index]),
          completed: true,
        }));
      }
    }
    return input;
  };

  const submit = async () => {
    if (!selectedProtocol || !selectedSetup) return;
    setBusy(true);
    setError(null);
    try {
      validateFeedback(selectedProtocol);
      let savedActivityId = activityId;
      if (!savedActivityId) {
        const activity = await createActivity(accessToken, idempotencyKey, {
          discipline: selectedProtocol.discipline,
          started_at: new Date(performedAt).toISOString(),
          timezone: timezone.trim(),
          duration_minutes: parsePositive(t, durationMinutes, t('calibration.field.totalDuration')),
          ...(protocolDistance(selectedProtocol) === undefined
            ? {}
            : { distance_meters: protocolDistance(selectedProtocol) }),
        });
        savedActivityId = activity.id;
        setActivityId(savedActivityId);
      }
      const calibrationHeartRate =
        selectedProtocol.protocol_type === 'submaximal_calibration' &&
        selectedProtocol.discipline !== 'swim'
          ? Number(
              parsePositive(
                t,
                drafts[
                  selectedProtocol.segments.find(
                    (segment) => isMainSegment(segment) && !segment.optional,
                  )?.segment_id ?? ''
                ]?.averageHeartRate ?? '',
                t('calibration.field.averageHeartRate'),
              ),
            )
          : undefined;
      await submitActivityRpe(
        accessToken,
        savedActivityId,
        parseRpe(t, sessionRpe, t('calibration.field.sessionRpe')),
        calibrationHeartRate,
      );
      for (const segment of selectedProtocol.segments) {
        const draft = drafts[segment.segment_id];
        if (!draft?.included) continue;
        await saveCalibrationObservation(
          accessToken,
          buildObservation(
            selectedProtocol,
            selectedSetup,
            segment,
            draft,
            savedActivityId,
          ),
        );
      }
      const evaluation = await evaluateCalibration(
        accessToken,
        savedActivityId,
        selectedProtocol.protocol_id,
      );
      setResult(evaluation);
      setStage('result');
      await load();
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : t('calibration.error.submitFailed'),
      );
    } finally {
      setBusy(false);
    }
  };

  const confirmThreshold = async () => {
    if (!result) return;
    setBusy(true);
    setError(null);
    try {
      const decision = await confirmCalibrationThreshold(accessToken, result.id);
      setThresholdDecision(decision);
      await load();
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : t('calibration.error.confirmFailed'),
      );
    } finally {
      setBusy(false);
    }
  };

  const rejectThreshold = async () => {
    if (!result) return;
    setBusy(true);
    setError(null);
    try {
      const decision = await rejectCalibrationThreshold(accessToken, result.id);
      setThresholdDecision(decision);
      await load();
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : t('calibration.error.rejectFailed'),
      );
    } finally {
      setBusy(false);
    }
  };

  const activateZones = async () => {
    if (!thresholdDecision?.zone_proposal_id) return;
    setBusy(true);
    setError(null);
    try {
      await approveZoneProposal(
        accessToken,
        thresholdDecision.zone_proposal_id,
        thresholdDecision.base_zone_profile_id,
      );
      setZonesActivated(true);
      await load();
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : t('calibration.error.zonesFailed'),
      );
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <SafeAreaView style={styles.centered}>
        <ActivityIndicator color={colors.primary} size="large" />
        <Text tone="textMuted">{t('calibration.loading')}</Text>
      </SafeAreaView>
    );
  }

  // A decision that is still open stays the one primary action of the result.
  const decisionOpen = result !== null && (
    (result.requires_athlete_confirmation && !thresholdDecision) ||
    (thresholdDecision?.state === 'accepted' && thresholdDecision.zone_proposal_state === 'pending' && !zonesActivated)
  );
  // The evaluation keeps the zone state it had when it was calculated. Once the
  // athlete has decided, the result shows that decision instead of asking again.
  const zoneOutcome: 'active' | 'unchanged' | null = zonesActivated ? 'active'
    : thresholdDecision?.state === 'rejected' || thresholdDecision?.zone_proposal_state === 'rejected' ? 'unchanged'
    : null;
  const visibleReasons = result?.reason_codes.filter(
    (reason) => !zoneOutcome || reason !== 'zone_profile_pending_athlete_confirmation',
  ) ?? [];

  return (
    <SafeAreaView edges={['top', 'bottom']} style={styles.safeArea}>
      <View style={styles.keyboard}>
        <FormScrollView
          contentContainerStyle={styles.content}
          showsVerticalScrollIndicator={false}
          style={styles.scroll}
        >
          <BrandedFormHeader caption={t('calibration.caption')} backLabel={t('calibration.back')} onBack={onBack} onSignOut={onSignOut} />
          {error ? <Notice tone="error">{error}</Notice> : null}

          {setups.length === 0 ? (
            <Panel divided={false}>
              <IconTile name="document" size={studioPresentation ? 'row' : 'focus'} />
              <Heading title={t('calibration.empty.title')} description={t('calibration.empty.body')} />
              <ActionButton label={t('calibration.empty.backToIntake')} onPress={onBack} />
            </Panel>
          ) : (
            <>
              <ChoiceChips
                isSelected={(protocolId) => selectedProtocolId === protocolId}
                mode="radio"
                onPress={setSelectedProtocolId}
                options={setups.flatMap((setup) => setup.protocol_id
                  ? [{ value: setup.protocol_id, label: t(disciplineLabels[setup.discipline]) }]
                  : [])}
              />

              {selectedProtocol && selectedSetup && stage === 'feedback' ? (
                <>
                  <Panel divided={false}>
                    <View
                      accessibilityLabel={t('calibration.painWarning')}
                      accessibilityRole="alert"
                      accessible
                      style={styles.painWarning}
                    >
                      <Icon name="warning" color={colors.destructive} />
                      <Text variant="label" tone="destructive" style={styles.grow}>{t('calibration.painWarning')}</Text>
                    </View>
                    <View style={styles.badges}>
                      <Tag
                        label={
                          selectedProtocol.protocol_type === 'field_test'
                            ? t('calibration.type.fieldTest')
                            : selectedProtocol.segments.some(isMaximalSegment)
                              ? t('calibration.type.calibration')
                              : t('calibration.type.submaximal')
                        }
                      />
                      <Tag label={t('calibration.reviewedVersion', { version: selectedProtocol.version })} tone="neutral" />
                    </View>
                    <Heading
                      description={t('calibration.guidanceIntro', { guidance: t(guidanceLabels[selectedSetup.guidance_mode]) })}
                      title={codeLabel(t, protocolLabels, selectedProtocol.protocol_id, 'calibration.protocol.other')}
                    />
                    <View style={styles.steps}>
                      {selectedProtocol.segments.map((segment) => (
                        <View key={segment.segment_id} style={styles.step}>
                          <View style={styles.stepNumber}>
                            <Text variant="caption" tone="primary">{segment.order}</Text>
                          </View>
                          <View style={styles.stepBody}>
                            <Text variant="label">
                              {codeLabel(t, purposeLabels, segment.purpose, 'calibration.purpose.other')}
                              {segment.optional ? ' · ' + t('calibration.optional') : ''}
                            </Text>
                            <Text variant="supporting">
                              {segment.duration_seconds
                                ? `${segment.duration_seconds / 60} min`
                                : `${segment.distance_meters} m`}
                              {' · '}{t('detail.zone', { value: segment.rpe_zone_number })}
                              {isMaximalSegment(segment)
                                ? ' · ' + t('detail.rpeRpe', { value: `${segment.target_rpe_min}–${segment.target_rpe_max}` })
                                : ' · ' + segment.rpe_training_type}
                            </Text>
                            {/* The zone-5 guidance describes a short all-out sprint; a sustained maximal test block is not one. */}
                            {isMaximalSegment(segment) ? null : (
                              <Text variant="supporting" tone="textMuted">{segment.rpe_description}</Text>
                            )}
                          </View>
                        </View>
                      ))}
                    </View>
                    {isVerificationBuild() ? (
                      <Text variant="caption" tone="textMuted">{t('calibration.protocolProvenance', { id: selectedProtocol.protocol_id, version: selectedProtocol.version, status: selectedProtocol.review_status })}</Text>
                    ) : null}
                  </Panel>

                  <Panel>
                    <Heading
                      description={t('calibration.observation.hint')}
                      kicker={t('calibration.observation.eyebrow')}
                      title={t('calibration.observation.title')}
                    />
                    <DayTimePicker
                      label={t('calibration.field.startTime')}
                      onChange={setPerformedAt}
                      timeZone={timezone}
                      valueIso={performedAt}
                    />
                    <DurationPicker
                      label={t('calibration.field.totalDuration')}
                      maxHours={24}
                      onChange={(seconds) => setDurationMinutes(seconds === null ? '' : String(seconds / 60))}
                      units={['hours', 'minutes']}
                      required
                      valueSeconds={durationMinutes === '' ? null : Math.round(Number(durationMinutes) * 60)}
                    />
                    <RpeSelect
                      disabled={busy}
                      discipline={selectedProtocol.discipline}
                      label={t('calibration.sessionFeel')}
                      onSelect={(value) => setSessionRpe(String(value))}
                      selectedValue={Number(sessionRpe) || null}
                    />

                    {needsSwimConditions(selectedProtocol) ? (
                      <Toggle
                        checked={swimConditionsConfirmed}
                        label={t('calibration.swimConditions', { pool: String(selectedSetup.pool_length_meters) })}
                        onPress={() =>
                          setSwimConditionsConfirmed((current) => !current)
                        }
                      />
                    ) : null}

                    {selectedProtocol.segments.map((segment) => {
                      const draft = drafts[segment.segment_id];
                      if (!draft) return null;
                      const main = isMainSegment(segment);
                      const runTest =
                        selectedProtocol.protocol_id ===
                          'start23_run_threshold_30min_v1' &&
                        segment.segment_id === 'test_30min';
                      const bikeFtp =
                        selectedProtocol.protocol_id ===
                          'start23_bike_ftp_30min_v1' &&
                        segment.segment_id === 'test_30min';
                      const bikeHr =
                        selectedProtocol.protocol_id ===
                          'start23_bike_fthr_20min_v1' &&
                        segment.segment_id === 'test_20min';
                      const swimTest =
                        selectedProtocol.protocol_id ===
                          'start23_swim_css_400_200_v1' &&
                        ['tt_400m', 'tt_200m'].includes(segment.segment_id);
                      const calibrationMain =
                        selectedProtocol.protocol_type ===
                          'submaximal_calibration' && main;
                      return (
                        <View key={segment.segment_id} style={styles.segmentBlock}>
                          <View style={styles.segmentHeading}>
                            <View style={styles.stepNumber}>
                              <Text variant="caption" tone="primary">{segment.order}</Text>
                            </View>
                            <Text variant="label" accessibilityRole="header" style={styles.grow}>
                              {codeLabel(t, purposeLabels, segment.purpose, 'calibration.purpose.other')}
                            </Text>
                          </View>
                          {segment.optional ? (
                            <Toggle
                              checked={draft.included}
                              label={t('calibration.optionalPerformed')}
                              onPress={() =>
                                updateDraft(segment.segment_id, {
                                  included: !draft.included,
                                })
                              }
                            />
                          ) : null}
                          {draft.included ? (
                            <>
                              <View style={styles.chipRow}>
                                <ToggleChip
                                  checked={draft.completed}
                                  label={t('calibration.completed')}
                                  onPress={() =>
                                    updateDraft(segment.segment_id, {
                                      completed: !draft.completed,
                                    })
                                  }
                                />
                                <ToggleChip
                                  checked={draft.interrupted}
                                  label={t('calibration.interrupted')}
                                  onPress={() =>
                                    updateDraft(segment.segment_id, {
                                      interrupted: !draft.interrupted,
                                    })
                                  }
                                />
                              </View>
                              {main ? (
                                <RpeSelect
                                  disabled={busy}
                                  discipline={selectedProtocol.discipline}
                                  label={t('calibration.blockFeel')}
                                  onSelect={(value) =>
                                    updateDraft(segment.segment_id, {
                                      blockRpe: String(value),
                                    })
                                  }
                                  selectedValue={Number(draft.blockRpe) || null}
                                />
                              ) : null}
                              {runTest ? (
                                <>
                                  <DurationPicker
                                    label={t('calibration.field.runAveragePace')}
                                    maxMinutes={20}
                                    onChange={(seconds) =>
                                      updateDraft(segment.segment_id, {
                                        averagePace: seconds === null ? '' : `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`,
                                      })
                                    }
                                    suffix="/km"
                                    units={['minutes', 'seconds']}
                                    valueSeconds={parseRunPace(draft.averagePace)}
                                  />
                                  <FormField
                                    inputMode="decimal"
                                    label={t('calibration.field.last20HeartRateOptional')}
                                    onChangeText={(value) =>
                                      updateDraft(segment.segment_id, {
                                        last20HeartRate: value,
                                      })
                                    }
                                    placeholder="bpm"
                                    value={draft.last20HeartRate}
                                  />
                                  <Toggle
                                    checked={draft.stableSegment}
                                    label={t('calibration.paceStable')}
                                    onPress={() =>
                                      updateDraft(segment.segment_id, {
                                        stableSegment: !draft.stableSegment,
                                      })
                                    }
                                  />
                                </>
                              ) : null}
                              {bikeFtp ? (
                                <>
                                  <FormField
                                    inputMode="decimal"
                                    label={t('calibration.field.last20PowerShort')}
                                    onChangeText={(value) =>
                                      updateDraft(segment.segment_id, {
                                        last20Power: value,
                                      })
                                    }
                                    placeholder={t('calibration.placeholder.watt')}
                                    value={draft.last20Power}
                                  />
                                  <Toggle
                                    checked={draft.calibratedPowerSource}
                                    label={t('calibration.powerCalibrated')}
                                    onPress={() =>
                                      updateDraft(segment.segment_id, {
                                        calibratedPowerSource:
                                          !draft.calibratedPowerSource,
                                      })
                                    }
                                  />
                                  <Toggle
                                    checked={draft.stableSegment}
                                    label={t('calibration.powerStable')}
                                    onPress={() =>
                                      updateDraft(segment.segment_id, {
                                        stableSegment: !draft.stableSegment,
                                      })
                                    }
                                  />
                                </>
                              ) : null}
                              {bikeHr ? (
                                <FormField
                                  inputMode="decimal"
                                  label={t('calibration.field.bikeTestHeartRate')}
                                  onChangeText={(value) =>
                                    updateDraft(segment.segment_id, {
                                      averageHeartRate: value,
                                    })
                                  }
                                  placeholder="bpm"
                                  value={draft.averageHeartRate}
                                />
                              ) : null}
                              {swimTest ? (
                                <DurationPicker
                                  label={t('calibration.field.swimDistanceTime', { distance: String(segment.distance_meters) })}
                                  maxMinutes={30}
                                  onChange={(seconds) =>
                                    updateDraft(segment.segment_id, {
                                      elapsedTime: seconds === null ? '' : String(seconds),
                                    })
                                  }
                                  units={['minutes', 'seconds']}
                                  valueSeconds={secondsOrNull(draft.elapsedTime)}
                                />
                              ) : null}
                              {(runTest || bikeFtp || bikeHr) ? (
                                <FormField
                                  inputMode="decimal"
                                  label={t('calibration.field.coverage')}
                                  onChangeText={(value) =>
                                    updateDraft(segment.segment_id, {
                                      completenessPercent: value,
                                    })
                                  }
                                  placeholder="95–100"
                                  unit="%"
                                  value={draft.completenessPercent}
                                />
                              ) : null}
                              {calibrationMain ? (
                                <>
                                  {selectedProtocol.discipline === 'swim' ? (
                                    <>
                                      <DurationPicker
                                        label={t('calibration.field.blockTotalTime')}
                                        maxMinutes={90}
                                        onChange={(seconds) =>
                                          updateDraft(segment.segment_id, {
                                            elapsedTime: seconds === null ? '' : String(seconds),
                                          })
                                        }
                                        units={['minutes', 'seconds']}
                                        valueSeconds={secondsOrNull(draft.elapsedTime)}
                                      />
                                      <FourTimes
                                        itemLabel={(n) => t('calibration.field.repetitionN', { n: String(n) })}
                                        label={t('calibration.field.fourRepetitionTimes')}
                                        maxMinutes={10}
                                        onChange={(value) =>
                                          updateDraft(segment.segment_id, {
                                            repetitionTimes: value,
                                          })
                                        }
                                        value={draft.repetitionTimes}
                                      />
                                      <FourTimes
                                        itemLabel={(n) => t('calibration.field.restN', { n: String(n) })}
                                        label={t('calibration.field.fourRestTimes')}
                                        maxMinutes={5}
                                        onChange={(value) =>
                                          updateDraft(segment.segment_id, {
                                            repetitionRests: value,
                                          })
                                        }
                                        value={draft.repetitionRests}
                                      />
                                    </>
                                  ) : (
                                    <FormField
                                      hint={t('calibration.averageHeartRateHint')}
                                      inputMode="decimal"
                                      label={t('calibration.field.averageHeartRate')}
                                      onChangeText={(value) =>
                                        updateDraft(segment.segment_id, {
                                          averageHeartRate: value,
                                        })
                                      }
                                      placeholder="bpm"
                                      value={draft.averageHeartRate}
                                    />
                                  )}
                                </>
                              ) : null}
                            </>
                          ) : null}
                        </View>
                      );
                    })}

                    {activityId ? <Notice>{t('calibration.retryNotice')}</Notice> : null}
                    <ActionButton
                      label={t('calibration.submit')}
                      loading={busy}
                      onPress={() => void submit()}
                    />
                  </Panel>

                  {priorResults.length > 0 ? (
                    <Panel style={styles.history}>
                      <Text variant="supporting" tone="textMuted">
                        {t(priorResults.length === 1 ? 'calibration.priorOne' : 'calibration.priorMany', { count: priorResults.length })}
                      </Text>
                      {priorResults.slice(0, 3).map((evaluation) => (
                        <ActionButton
                          key={evaluation.id}
                          label={t('calibration.viewResult', { date: new Date(evaluation.created_at).toLocaleDateString(locale) })}
                          onPress={() => openPriorResult(evaluation)}
                          secondary
                        />
                      ))}
                    </Panel>
                  ) : null}
                </>
              ) : null}

              {stage === 'result' && result ? (
                <Panel divided={false}>
                  <Heading kicker={t('calibration.result.eyebrow')} title={t(resultLabels[result.status])} />
                  <View style={styles.badges}>
                    <Tag label={t('calibration.confidence', { value: codeLabel(t, confidenceLabels, result.confidence, 'calibration.confidenceLevel.other') })} />
                    <Tag label={t('calibration.zoneStatus', { value: zoneOutcome === 'active' ? t('calibration.zoneState.active')
                      : zoneOutcome === 'unchanged' ? t('calibration.zoneState.unchanged')
                      : codeLabel(t, zoneStateLabels, result.zone_status, 'calibration.zoneState.other') })}
                      tone={zoneOutcome === 'active' ? 'success' : zoneOutcome === 'unchanged' ? 'neutral' : 'warning'} />
                  </View>
                  {result.thresholds.map((threshold) => (
                    <View key={threshold.metric_kind} style={styles.resultMetric}>
                      <Text variant="supporting" tone="textMuted">
                        {t(metricLabels[threshold.metric_kind])}
                      </Text>
                      <Text variant="numeric" tone="primary">
                        {zoneValue(threshold.metric_kind, threshold.value)}
                      </Text>
                    </View>
                  ))}
                  {result.zone_profiles.map((profile) => (
                    <View key={profile.metric_kind} style={styles.resultMetric}>
                      <Text variant="supporting" tone="textMuted">
                        {t(metricLabels[profile.metric_kind])}
                        {' · ' + t(profile.is_primary ? 'calibration.primary' : 'calibration.secondary')}
                      </Text>
                      <ZoneTable boundaries={profile.boundaries} metricKind={profile.metric_kind} />
                      <Text variant="caption" tone="textMuted">{boundarySourceLabel(t, profile.boundary_source)} · {versionLabel(t, profile.zone_model_version)}</Text>
                    </View>
                  ))}
                  <Text variant="caption" tone="textMuted">{t('calibration.rulesProvenance', { version: versionLabel(t, result.ruleset_version) })}{result.zone_model_version ? ' · ' + t('calibration.modelProvenance', { version: versionLabel(t, result.zone_model_version) }) : ''}</Text>
                  {visibleReasons.length > 0 ? (
                    <View style={styles.reasons}>
                      {[...new Set(visibleReasons.map((reason) => codeLabel(t, reasonLabels, reason, 'calibration.reason.other')))].map((reason) => (
                        <Text key={reason} variant="supporting" tone="textMuted">
                          • {reason}
                        </Text>
                      ))}
                    </View>
                  ) : null}
                  {result.requires_athlete_confirmation && !thresholdDecision ? (
                    <>
                      <Notice>{t('calibration.confirmHint')}</Notice>
                      <ActionButton
                        label={t('calibration.confirmThreshold')}
                        loading={busy}
                        onPress={() => void confirmThreshold()}
                      />
                      <ActionButton
                        disabled={busy}
                        label={t('calibration.rejectThreshold')}
                        onPress={() => void rejectThreshold()}
                        secondary
                      />
                    </>
                  ) : null}
                  {thresholdDecision?.state === 'accepted' &&
                  thresholdDecision.zone_proposal_state === 'pending' &&
                  !zonesActivated ? (
                    <>
                      <Notice>{t('calibration.thresholdAccepted')}</Notice>
                      <ActionButton
                        label={t('calibration.confirmZones')}
                        loading={busy}
                        onPress={() => void activateZones()}
                      />
                    </>
                  ) : null}
                  {thresholdDecision?.state === 'rejected' ? (
                    <Notice>{t('calibration.thresholdRejected')}</Notice>
                  ) : null}
                  {thresholdDecision?.state === 'accepted' &&
                  thresholdDecision.zone_proposal_state === 'rejected' ? (
                    <Notice>{t('calibration.zoneProposalRejected')}</Notice>
                  ) : null}
                  {zonesActivated ? (
                    <Notice tone="success">{t('calibration.zonesActive')}</Notice>
                  ) : null}
                  <ActionButton
                    label={t('calibration.newAttempt')}
                    onPress={() => {
                      if (selectedProtocol) resetAttempt(selectedProtocol);
                    }}
                    secondary={decisionOpen || zonesActivated}
                  />
                  {zonesActivated ? (
                    <ActionButton label={t('calibration.continue')} onPress={onBack} />
                  ) : (
                    <Button label={t('calibration.back')} onPress={onBack} variant={studioPresentation ? 'tertiary' : 'outline'} />
                  )}
                </Panel>
              ) : null}
            </>
          )}
        </FormScrollView>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { backgroundColor: colors.background, flex: 1 }, keyboard: { flex: 1 }, scroll: { flex: 1 },
  centered: { alignItems: 'center', backgroundColor: colors.background, flex: 1, gap: space[16], justifyContent: 'center' },
  content: { alignSelf: 'center', width: '100%', maxWidth: layout.readingWidth, gap: screenGap, padding: layout.phoneGutter, paddingBottom: space[48] },
  grow: { flex: 1, minWidth: 0 },
  badges: { flexDirection: 'row', flexWrap: 'wrap', gap: space[8] },
  painWarning: { flexDirection: 'row', alignItems: 'center', gap: space[12], backgroundColor: colors.destructiveSoft, borderRadius: radius.inset, padding: space[12] },
  steps: { gap: space[12] },
  step: { alignItems: 'flex-start', flexDirection: 'row', gap: space[12] },
  stepNumber: { alignItems: 'center', backgroundColor: colors.primarySoft, borderRadius: radius.pill, justifyContent: 'center', minHeight: 24, minWidth: 24 },
  stepBody: { flex: 1, minWidth: 0, gap: 2 },
  segmentBlock: { borderTopColor: colors.border, borderTopWidth: StyleSheet.hairlineWidth, gap: space[12], paddingTop: space[16] },
  segmentHeading: { alignItems: 'center', flexDirection: 'row', gap: space[8] },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: space[8] },
  fourTimes: { gap: space[8] },
  timeGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: space[8] },
  timeCell: { flexGrow: 1, flexBasis: '45%', minWidth: 120 },
  history: { gap: space[12] },
  resultMetric: { borderTopColor: colors.border, borderTopWidth: StyleSheet.hairlineWidth, gap: space[8], paddingTop: space[12] },
  reasons: { gap: space[4] },
});
