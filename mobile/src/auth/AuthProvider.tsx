import { isAuthRetryableFetchError, type Session } from '@supabase/supabase-js';
import * as SecureStore from 'expo-secure-store';
import {
  createContext,
  type PropsWithChildren,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { AppState, Platform } from 'react-native';

import { useLanguage } from '../i18n/LanguageProvider';
import {
  getSupabaseClient,
  supabaseConfigurationError,
} from '../lib/supabase';

const refreshTokenKey = 'start23.refresh-token';
// How long sign-out waits for Supabase to revoke the login before it signs the
// athlete out on this device anyway. Supabase waits up to 5 s for its own lock.
const signOutWaitMs = 6000;

function settleWithin(operation: Promise<unknown>, ms: number): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    void operation.catch(() => undefined).finally(() => {
      clearTimeout(timer);
      resolve();
    });
  });
}

type AuthContextValue = {
  session: Session | null;
  loading: boolean;
  configurationError: string | null;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

async function readRefreshToken(): Promise<string | null> {
  if (Platform.OS === 'web') {
    return null;
  }
  return SecureStore.getItemAsync(refreshTokenKey);
}

async function writeRefreshToken(refreshToken: string | null): Promise<void> {
  if (Platform.OS === 'web') {
    return;
  }
  if (refreshToken === null) {
    await SecureStore.deleteItemAsync(refreshTokenKey);
    return;
  }
  await SecureStore.setItemAsync(refreshTokenKey, refreshToken, {
    keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
  });
}

export function AuthProvider({ children }: PropsWithChildren) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  // Set by an explicit sign-out; only a new sign-in clears it.
  const signedOut = useRef(false);
  const { t } = useLanguage();

  useEffect(() => {
    if (supabaseConfigurationError) {
      setLoading(false);
      return;
    }

    const supabase = getSupabaseClient();
    let mounted = true;
    // Set while a saved login could not be checked because Supabase was
    // unreachable or failing; the next return to the app tries it again.
    let restorePending = false;
    const restoreSavedSession = async () => {
      const refreshToken = await readRefreshToken();
      if (!refreshToken) return;
      let result: Awaited<ReturnType<typeof supabase.auth.refreshSession>>;
      try {
        result = await supabase.auth.refreshSession({ refresh_token: refreshToken });
      } catch {
        restorePending = true;
        return;
      }
      const { data, error } = result;
      if (!error) {
        restorePending = false;
        if (mounted && !signedOut.current) setSession(data.session);
        return;
      }
      if (isAuthRetryableFetchError(error)) {
        // Offline or a Supabase outage says nothing about the saved login:
        // keep it instead of forcing the athlete to sign in again.
        restorePending = true;
        return;
      }
      // Supabase rejected the saved login itself.
      restorePending = false;
      await writeRefreshToken(null);
    };
    const bootstrap = async () => {
      try {
        await restoreSavedSession();
      } finally {
        if (mounted) {
          setLoading(false);
        }
      }
    };

    void bootstrap();
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (event === 'SIGNED_IN') signedOut.current = false;
      // A refresh still running when the athlete signed out must not sign them back in.
      if (nextSession && signedOut.current) return;
      if (nextSession) restorePending = false;
      if (mounted) {
        setSession(nextSession);
      }
      void writeRefreshToken(nextSession?.refresh_token ?? null).catch(() => {
        // The in-memory session remains usable; the next launch will require login.
      });
    });
    const appStateSubscription = AppState.addEventListener('change', (state) => {
      if (state === 'active') {
        supabase.auth.startAutoRefresh();
        if (restorePending) void restoreSavedSession().catch(() => undefined);
      } else {
        supabase.auth.stopAutoRefresh();
      }
    });

    return () => {
      mounted = false;
      subscription.unsubscribe();
      appStateSubscription.remove();
      supabase.auth.stopAutoRefresh();
    };
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      loading,
      configurationError: supabaseConfigurationError ? t(supabaseConfigurationError) : null,
      signOut: async () => {
        if (supabaseConfigurationError) {
          return;
        }
        const supabase = getSupabaseClient();
        signedOut.current = true;
        supabase.auth.stopAutoRefresh();
        // Revoking the login on the server is best effort, as in Supabase itself:
        // a failing, slow or locked revoke never keeps the athlete signed in here.
        await settleWithin(supabase.auth.signOut({ scope: 'local' }), signOutWaitMs);
        await writeRefreshToken(null).catch(() => undefined);
        setSession(null);
      },
    }),
    [loading, session, t],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return value;
}
