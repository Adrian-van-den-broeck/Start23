import { useLocalSearchParams, useRouter } from 'expo-router';

import type { Discipline } from '@/api/types';
import { useAuth } from '@/auth/AuthProvider';
import { backToPreviousOrPlanning } from '@/lib/navigation';
import { CalibrationScreen } from '@/screens/CalibrationScreen';

const disciplines: readonly Discipline[] = ['swim', 'bike', 'run'];

export default function TestsRoute() {
  const router = useRouter();
  const { session, signOut } = useAuth();
  const params = useLocalSearchParams<{ discipline?: string }>();
  // Only a known discipline preselects a tab; anything else keeps the default.
  const initialDiscipline = disciplines.find((item) => item === params.discipline);
  if (!session) return null;
  return (
    <CalibrationScreen
      accessToken={session.access_token}
      initialDiscipline={initialDiscipline}
      onBack={() => backToPreviousOrPlanning(router)}
      onSignOut={signOut}
    />
  );
}
