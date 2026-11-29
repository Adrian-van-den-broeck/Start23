import { Redirect } from 'expo-router';
import { createContext, useCallback, useContext, useEffect, useRef, useState, type PropsWithChildren } from 'react';
import { getOnboarding } from '../api/client';
import type { OnboardingState } from '../api/types';
import { ScreenState } from '../components/ScreenState';
import { useActivityFlow } from '../features/activities/ActivityFlowProvider';
import { PlanningFlowProvider } from '../features/planning/PlanningFlowProvider';
import { useLanguage } from '../i18n/LanguageProvider';
import { PlanningPresentationProvider } from './PlanningPresentationProvider';

type Gate = 'idle' | 'loading' | 'ready' | 'onboarding' | 'failed';
const GateContext = createContext<{
  gate: Gate;
  failedRequestId: string | null;
  retry: () => void;
  requestTraining: () => void;
  takeOnboardingSnapshot: () => OnboardingState | undefined;
  onboardingCompleted: (completed: OnboardingState) => void;
} | null>(null);

export function useOnboardingSnapshot() {
  return useContext(GateContext)?.takeOnboardingSnapshot;
}

// Onboarding calls this before it opens training. Without it the gate still
// holds the 'onboarding' answer read at entry and would redirect straight back.
export function useOnboardingCompleted() {
  return useContext(GateContext)?.onboardingCompleted;
}

// Retained above the authenticated Stack after first ready training entry.
// The authenticated layout keys this host by athlete identity, never by token.
export function TrainingFlowHost({ accessToken, athleteIdentity, children }: PropsWithChildren<{
  accessToken: string; athleteIdentity: string;
}>) {
  const { planningActivityVersion } = useActivityFlow();
  const [gate, setGate] = useState<Gate>('idle');
  const [failedRequestId, setFailedRequestId] = useState<string | null>(null);
  const [readySnapshot, setReadySnapshot] = useState<OnboardingState | null>(null);
  const onboardingSnapshot = useRef<{ token: string; state: OnboardingState } | null>(null);
  const takeOnboardingSnapshot = useCallback(() => {
    const snapshot = onboardingSnapshot.current;
    onboardingSnapshot.current = null;
    return snapshot?.token === accessToken ? snapshot.state : undefined;
  }, [accessToken]);
  // The completed state the server returned when onboarding finished, so the
  // next readiness check opens training without another onboarding read.
  const completedSnapshot = useRef<{ token: string; state: OnboardingState } | null>(null);
  const onboardingCompleted = useCallback((completed: OnboardingState) => {
    onboardingSnapshot.current = null;
    completedSnapshot.current = completed.current_step === 'completed' ? { token: accessToken, state: completed } : null;
    setGate((current) => current === 'ready' ? current : 'idle');
  }, [accessToken]);
  const [attempt, setAttempt] = useState(0);
  const [trainingRequested, setTrainingRequested] = useState(false);
  const requestTraining = useCallback(() => {
    setTrainingRequested(true);
    setAttempt((value) => value + 1);
  }, []);
  useEffect(() => {
    if (!trainingRequested || gate === 'ready') return;
    onboardingSnapshot.current = null;
    const completed = completedSnapshot.current;
    completedSnapshot.current = null;
    if (completed?.token === accessToken) {
      setReadySnapshot(completed.state);
      setGate('ready');
      return;
    }
    let current = true;
    setGate('loading');
    getOnboarding(accessToken, { initialReadiness: true }).then((state) => {
      if (current) {
        if (state.current_step === 'completed') setReadySnapshot(state);
        else onboardingSnapshot.current = { token: accessToken, state };
        setGate(state.current_step === 'completed' ? 'ready' : 'onboarding');
      }
    }).catch((error: unknown) => {
      if (!current) return;
      setFailedRequestId(error instanceof Error && 'requestId' in error && typeof error.requestId === 'string' ? error.requestId : null);
      setGate('failed');
    });
    return () => { current = false; };
    // A ready host survives navigation and token refresh. Failed reads retry explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trainingRequested, accessToken, attempt]);

  return <GateContext.Provider value={{ gate, failedRequestId, requestTraining, takeOnboardingSnapshot, onboardingCompleted, retry: () => setAttempt((value) => value + 1) }}>
    {gate === 'ready' ? <PlanningFlowProvider accessToken={accessToken} athleteIdentity={athleteIdentity} initialOnboarding={readySnapshot ?? undefined} planningActivityVersion={planningActivityVersion}>
      <PlanningPresentationProvider>{children}</PlanningPresentationProvider>
    </PlanningFlowProvider> : children}
  </GateContext.Provider>;
}

// Keep the authenticated Stack mounted during readiness: replacing it with a
// spinner would erase task -> root navigation before the gate could finish.
export function TrainingReadiness() {
  const { t } = useLanguage();
  const value = useContext(GateContext);
  const requestTraining = value?.requestTraining;
  useEffect(() => { requestTraining?.(); }, [requestTraining]);
  if (!value) throw new Error('Training readiness requires the authenticated host');
  const { gate, failedRequestId, retry } = value;
  if (gate === 'onboarding') return <Redirect href="/onboarding" />;
  if (gate === 'failed') return <ScreenState title={t('shell.readinessFailed')} message={failedRequestId
    ? `${t('shell.readinessFailedText')} ${t('shell.readinessReference', { reference: failedRequestId })}`
    : t('shell.readinessFailedText')}
    action={{ label: t('shell.retry'), onPress: retry }} />;
  return <ScreenState loading title={t('shell.readinessLoading')} />;
}
