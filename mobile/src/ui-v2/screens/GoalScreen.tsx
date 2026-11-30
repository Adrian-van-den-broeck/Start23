import { Alert, Modal, StyleSheet, View } from 'react-native';
import type { Discipline, PrimaryRaceGoal } from '../../api/types';
import { useLanguage, type TranslationKey } from '../../i18n/LanguageProvider';
import { formatDistance } from '../../lib/distance';
import { formatClockDuration } from '../../lib/onboardingForms';
import { CardDivider, Surface } from '../../ui-v3/screens/support';
import { Button } from '../primitives/Button';
import { Screen } from '../primitives/Screen';
import { Text } from '../primitives/Text';
import { space } from '../tokens';

const raceTypeLabels: Record<PrimaryRaceGoal['race_type'], TranslationKey> = {
  run: 'common.run',
  bike: 'common.bike',
  swim: 'common.swim',
  triathlon: 'onboarding.goal.raceType.triathlon',
  duathlon: 'onboarding.goal.raceType.duathlon',
};

const disciplineLabels: Record<Discipline, TranslationKey> = {
  swim: 'common.swim',
  bike: 'common.bike',
  run: 'common.run',
};

/** Whole days from the athlete's local today to the race date (both date-only). */
export function daysUntil(raceDate: string, today: string): number {
  const day = 24 * 60 * 60 * 1000;
  return Math.round(
    (Date.parse(`${raceDate}T12:00:00Z`) - Date.parse(`${today}T12:00:00Z`)) / day,
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return <View style={styles.row} accessible accessibilityLabel={`${label}: ${value}`}>
    <Text variant="supporting" tone="textMuted">{label}</Text>
    <Text variant="body">{value}</Text>
  </View>;
}

export function GoalScreen({ goal, today, busy, maintenanceMarked, onMarkAchieved, onClose }: {
  goal: PrimaryRaceGoal | null; today: string; busy: boolean; maintenanceMarked: boolean;
  onMarkAchieved: () => void; onClose: () => void;
}) {
  const { t, locale, language } = useLanguage();
  if (!goal) return null;
  const remaining = daysUntil(goal.race_date, today);
  const date = new Date(`${goal.race_date}T12:00:00`).toLocaleDateString(locale, {
    weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
  });
  const countdown = remaining > 1 ? t('planning.goal.countdown', { count: remaining })
    : remaining === 1 ? t('planning.goal.countdownOne')
      : remaining === 0 ? t('planning.goal.today') : t('planning.goal.passed');
  const distances = (['swim', 'bike', 'run'] as const).flatMap((discipline) => {
    const meters = goal[`${discipline}_distance_meters`];
    return meters ? [{ discipline, value: formatDistance(meters, discipline, language) }] : [];
  });
  const confirm = () => Alert.alert(t('planning.goal.confirmTitle'), t('planning.goal.confirmMessage'), [
    { text: t('planning.cancel'), style: 'cancel' },
    { text: t('planning.confirm'), onPress: onMarkAchieved },
  ]);
  return <Modal testID="goal-modal" animationType="none" visible onRequestClose={onClose}>
    <Screen title={t('planning.goal.title')} onBack={onClose}>
      <View style={styles.content}>
        <View style={styles.lead}>
          <Text variant="screenTitle" accessibilityRole="header">{goal.race_name}</Text>
          <Text variant="body" tone="primary">{countdown}</Text>
        </View>
        <Surface style={styles.details}>
          <Row label={t('planning.goal.date')} value={date} />
          <CardDivider />
          <Row label={t('planning.goal.sport')} value={t(raceTypeLabels[goal.race_type])} />
          {distances.map((item) => <View key={item.discipline} style={styles.details}>
            <CardDivider />
            <Row label={distances.length > 1 ? t(disciplineLabels[item.discipline]) : t('planning.goal.distance')} value={item.value} />
          </View>)}
          <CardDivider />
          <Row label={t('planning.goal.targetTime')} value={formatClockDuration(goal.total_target_time_seconds)} />
          {goal.specific_focus ? <><CardDivider /><Row label={t('planning.goal.focus')} value={goal.specific_focus} /></> : null}
        </Surface>
        <Button variant="secondary" disabled={busy || maintenanceMarked} onPress={confirm}
          label={maintenanceMarked ? t('planning.goal.maintenanceConfirmed') : t('planning.goal.markAchieved', { name: goal.race_name })} />
      </View>
    </Screen>
  </Modal>;
}

const styles = StyleSheet.create({
  content: { gap: space[24] },
  lead: { gap: space[8] },
  details: { gap: space[12] },
  row: { gap: space[4] },
});
