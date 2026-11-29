import { type Href, useIsFocused, useRouter } from 'expo-router';
import { useCallback } from 'react';

import { useAuth } from '@/auth/AuthProvider';
import { useOnboardingCompleted, useOnboardingSnapshot } from '@/navigation/TrainingFlowHost';
import type { OnboardingState } from '@/api/types';
import { OnboardingScreen } from '@/screens/OnboardingScreen';

export default function OnboardingRoute() {
  const router = useRouter();
  const active = useIsFocused();
  const { session, signOut } = useAuth();
  const takeOnboardingSnapshot = useOnboardingSnapshot();
  const onboardingCompleted = useOnboardingCompleted();
  // Update the training gate first, or it redirects Week straight back here.
  const openPlanning = useCallback((completed: OnboardingState) => {
    onboardingCompleted?.(completed);
    router.replace('/planning');
  }, [onboardingCompleted, router]);
  if (!session) return null;
  return (
    <OnboardingScreen
      accessToken={session.access_token}
      active={active}
      takeOnboardingSnapshot={takeOnboardingSnapshot}
      onOpenCalibration={(discipline) =>
        router.push((discipline ? `/tests?discipline=${discipline}` : '/tests') as Href)
      }
      onOpenPlanning={openPlanning}
      onSignOut={signOut}
    />
  );
}
