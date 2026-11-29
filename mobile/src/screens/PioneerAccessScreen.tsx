import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';
import { FormScrollView } from '../components/FormScrollView';
import { SafeAreaView } from 'react-native-safe-area-context';
import { getPioneerRedemption, redeemPioneerAccess } from '../api/client';
import type { PioneerRedemption } from '../api/types';
import { useLanguage } from '../i18n/LanguageProvider';
import { AppHeader } from '../ui-v2/components/AppHeader';
import { Button } from '../ui-v2/primitives/Button';
import { Input } from '../ui-v2/primitives/Input';
import { Notice } from '../ui-v2/primitives/Notice';
import { Text } from '../ui-v2/primitives/Text';
import { colors, layout, space } from '../ui-v2/tokens';
import { studioPresentation } from '../ui-v3/presentation';
import { Kicker, Panel, screenGap } from '../ui-v3/screens/support';

type Props = {
  accessToken: string;
  onBack: () => void;
};

function newIdempotencyKey(): string {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (value) => {
    const random = Math.floor(Math.random() * 16);
    const digit = value === 'x' ? random : (random & 0x3) | 0x8;
    return digit.toString(16);
  });
}

export function PioneerAccessScreen({ accessToken, onBack }: Props) {
  const { t, locale } = useLanguage();
  const [code, setCode] = useState('');
  const [redemption, setRedemption] = useState<PioneerRedemption | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const attemptRef = useRef<{ code: string; key: string } | null>(null);
  const inFlightRef = useRef(false);

  useEffect(() => {
    let mounted = true;
    getPioneerRedemption(accessToken)
      .then((current) => {
        if (mounted) setRedemption(current);
      })
      .catch((caught: unknown) => {
        if (mounted) {
          setError(
            caught instanceof Error
              ? caught.message
              : t('integrations.account.pioneerLoadFailed'),
          );
        }
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });
    return () => {
      mounted = false;
    };
  }, [accessToken]);

  const redeem = async () => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setSubmitting(true);
    setError(null);
    try {
      const normalized = code.trim().toUpperCase();
      const attempt = attemptRef.current?.code === normalized
        ? attemptRef.current : { code: normalized, key: newIdempotencyKey() };
      attemptRef.current = attempt;
      const next = await redeemPioneerAccess(
        accessToken,
        attempt.key,
        normalized,
      );
      setRedemption(next);
      setCode('');
      attemptRef.current = null;
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : t('integrations.account.pioneerRedeemFailed'),
      );
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
    }
  };

  return <SafeAreaView edges={['top', 'bottom']} style={styles.safeArea}>
    <FormScrollView contentContainerStyle={styles.content}>
        {/* V3 names the page in the masthead, so the title is not repeated below it. */}
        <AppHeader title={studioPresentation ? t('integrations.account.pioneerTitle') : 'WOMBO'} onBack={onBack} backLabel={t('planning.profile')} landscape="ridges" />
        <Panel divided={false}>
          <Kicker>{t('integrations.account.pioneerBadge')}</Kicker>
          {studioPresentation ? null : <Text variant="sectionTitle" accessibilityRole="header">{t('integrations.account.pioneerTitle')}</Text>}
          <Text variant={studioPresentation ? 'supporting' : 'body'} tone="textMuted">{t('integrations.account.pioneerBody')}</Text>
          {loading ? <ActivityIndicator color={colors.primary} /> : null}
          {redemption ? <View accessibilityRole="summary"><Notice tone="success" title={t('integrations.account.pioneerActive')}>
            {t('integrations.account.pioneerRedeemedAt', { date: new Date(redemption.redeemed_at).toLocaleString(locale) })}
          </Notice></View> : <>
            <Input autoCapitalize="characters" editable={!submitting} label={t('integrations.account.pioneerCode')} maxLength={32}
              onChangeText={(value) => {
                setCode(value.toUpperCase());
                setError(null);
              }} placeholder="PIONEER-XXXX" value={code} icon="document" />
            <Button label={t('integrations.account.pioneerRedeem')} busy={submitting} disabled={submitting || code.trim().length < 8} onPress={() => void redeem()} />
          </>}
          {error ? <View accessible accessibilityRole="alert" accessibilityLabel={error}><Notice tone="error">{error}</Notice></View> : null}
        </Panel>
      </FormScrollView>
  </SafeAreaView>;
}
const styles = StyleSheet.create({
  safeArea: { backgroundColor: colors.background, flex: 1 },
  content: { alignSelf: 'center', width: '100%', maxWidth: layout.readingWidth, gap: screenGap, padding: layout.phoneGutter, paddingBottom: space[48] },
});
