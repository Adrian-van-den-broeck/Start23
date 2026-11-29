import { act, render, waitFor } from '@testing-library/react-native';
import { AuthApiError, AuthRetryableFetchError, type Session } from '@supabase/supabase-js';
import * as SecureStore from 'expo-secure-store';
import { AppState, type AppStateStatus } from 'react-native';

import { LanguageProvider } from '../i18n/LanguageProvider';
import { getSupabaseClient } from '../lib/supabase';
import { AuthProvider, useAuth } from './AuthProvider';

jest.mock('expo-secure-store', () => ({ getItemAsync: jest.fn(), setItemAsync: jest.fn(), deleteItemAsync: jest.fn(), WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'device-only' }));
jest.mock('../lib/supabase', () => ({ getSupabaseClient: jest.fn(), supabaseConfigurationError: null }));

const refreshTokenKey = 'start23.refresh-token';
const session = { access_token: 'access', refresh_token: 'rotated-refresh-token' } as Session;
let auth: ReturnType<typeof useAuth>;
let appStateListener: ((state: AppStateStatus) => void) | undefined;
function Probe() { auth = useAuth(); return null; }

let authListener: ((event: string, next: Session | null) => void) | undefined;
function supabaseWith(refreshSession: jest.Mock, signOut: jest.Mock = jest.fn()) {
  jest.mocked(getSupabaseClient).mockReturnValue({ auth: {
    refreshSession, signOut,
    onAuthStateChange: jest.fn((listener: typeof authListener) => {
      authListener = listener;
      return { data: { subscription: { unsubscribe: jest.fn() } } };
    }),
    startAutoRefresh: jest.fn(), stopAutoRefresh: jest.fn(),
  } } as never);
}
const restored = () => jest.fn().mockResolvedValue({ data: { session, user: null }, error: null });

async function launch() {
  await render(<LanguageProvider><AuthProvider><Probe /></AuthProvider></LanguageProvider>);
  await waitFor(() => expect(auth.loading).toBe(false));
}

beforeEach(() => {
  jest.clearAllMocks();
  jest.mocked(SecureStore.getItemAsync).mockImplementation(async (key) => key === refreshTokenKey ? 'saved-refresh-token' : null);
  jest.spyOn(AppState, 'addEventListener').mockImplementation((_type, listener) => {
    appStateListener = listener as (state: AppStateStatus) => void;
    return { remove: jest.fn() } as never;
  });
});

test('an offline or failing Supabase keeps the saved login and retries it on return to the app', async () => {
  const refreshSession = jest.fn()
    .mockResolvedValueOnce({ data: { session: null, user: null }, error: new AuthRetryableFetchError('Network request failed', 0) })
    .mockResolvedValueOnce({ data: { session, user: null }, error: null });
  supabaseWith(refreshSession);

  await launch();

  expect(auth.session).toBeNull();
  expect(SecureStore.deleteItemAsync).not.toHaveBeenCalled();
  await act(async () => { appStateListener?.('active'); });
  await waitFor(() => expect(auth.session).toBe(session));
  expect(refreshSession).toHaveBeenNthCalledWith(2, { refresh_token: 'saved-refresh-token' });
  expect(SecureStore.deleteItemAsync).not.toHaveBeenCalled();
});

test('a network exception during the refresh also keeps the saved login', async () => {
  supabaseWith(jest.fn().mockRejectedValue(new TypeError('Network request failed')));

  await launch();

  expect(auth.session).toBeNull();
  expect(SecureStore.deleteItemAsync).not.toHaveBeenCalled();
});

test('a login that Supabase rejects is removed from the device', async () => {
  const refreshSession = jest.fn().mockResolvedValue({ data: { session: null, user: null }, error: new AuthApiError('Invalid Refresh Token', 400, 'refresh_token_not_found') });
  supabaseWith(refreshSession);

  await launch();

  expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(refreshTokenKey);
  await act(async () => { appStateListener?.('active'); });
  expect(refreshSession).toHaveBeenCalledTimes(1);
});

test('signing out ends the session on this device even when Supabase never answers', async () => {
  supabaseWith(restored(), jest.fn(() => new Promise(() => undefined)));
  await launch();
  expect(auth.session).toBe(session);

  jest.useFakeTimers();
  try {
    let finished = false;
    await act(async () => { void auth.signOut().then(() => { finished = true; }); });
    expect(finished).toBe(false);
    await act(async () => { await jest.advanceTimersByTimeAsync(6000); });
    expect(finished).toBe(true);
  } finally {
    jest.useRealTimers();
  }
  expect(auth.session).toBeNull();
  expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(refreshTokenKey);
});

test('a failed revoke still signs out, and a late token refresh does not sign the athlete back in', async () => {
  supabaseWith(restored(), jest.fn().mockRejectedValue(new TypeError('Network request failed')));
  await launch();

  await act(async () => { await auth.signOut(); });
  expect(auth.session).toBeNull();
  expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith(refreshTokenKey);

  await act(async () => { authListener?.('TOKEN_REFRESHED', session); });
  expect(auth.session).toBeNull();
  const next = { access_token: 'second', refresh_token: 'second-refresh' } as Session;
  await act(async () => { authListener?.('SIGNED_IN', next); });
  expect(auth.session).toBe(next);
});
