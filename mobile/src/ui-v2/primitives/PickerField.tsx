import type { RefObject } from 'react';
import { StyleSheet, View } from 'react-native';
import { MotionPressable as Pressable } from '../../components/MotionPressable';

import { studioPresentation } from '../../ui-v3/presentation';
import { colors, layout, radius, space } from '../tokens';
import { FormField } from './FormField';
import { Icon, type IconName } from './Icon';
import { IconTile } from './IconTile';
import { useCompactField } from './Input';
import { Text } from './Text';

// The closed state of a sheet picker: one tappable row with the current value,
// and a separate clear button when the value is optional. It sits among text
// inputs, so its value, icon and spacing follow Input rather than a style of its own.
export function PickerField({ label, required = false, optionalLabel, display, placeholder, spokenValue, openHint, onOpen,
  clearLabel, onClear, icon, error, hint, focusRef }: {
  label: string; required?: boolean; optionalLabel?: string; display: string | null; placeholder: string; spokenValue: string;
  openHint: string; onOpen: () => void; clearLabel?: string; onClear?: () => void; icon?: IconName;
  error?: string; hint?: string; focusRef?: RefObject<View | null>;
}) {
  const compact = useCompactField();
  const inlineIcon = icon && !compact ? icon : undefined;
  return <FormField label={required ? `${label} *` : label} optionalLabel={optionalLabel} hint={hint} error={error}>
    {() => <View style={{ gap: space[8] }}>
      {icon && compact && !studioPresentation ? <IconTile name={icon} size="field" /> : null}
      <View style={[styles.field, error ? styles.fieldError : null]}>
        <Pressable ref={focusRef} accessibilityRole="button" accessibilityLabel={`${optionalLabel ? `${label} ${optionalLabel}` : label}: ${spokenValue}`}
          accessibilityHint={openHint} onPress={onOpen} pressedScale={1}
          style={({ pressed }) => [styles.trigger, !inlineIcon && styles.triggerPlain, pressed && styles.pressed]}>
          {inlineIcon ? <IconTile name={inlineIcon} size="field" /> : null}
          <Text tone={display ? 'text' : 'textMuted'} accessible={false} numberOfLines={1} style={styles.value}>
            {display ?? placeholder}
          </Text>
          {onClear ? null : <Icon name="chevronDown" size={20} color={colors.textMuted} />}
        </Pressable>
        {onClear ? <Pressable accessibilityRole="button" accessibilityLabel={clearLabel} onPress={onClear}
          style={({ pressed }) => [styles.clear, pressed && styles.pressed]}>
          <Icon name="close" size={20} color={colors.textMuted} />
        </Pressable> : null}
      </View>
    </View>}
  </FormField>;
}

const styles = StyleSheet.create({
  field: { minHeight: layout.fieldHeight, flexDirection: 'row', alignItems: 'center', backgroundColor: colors.surface,
    borderColor: colors.borderControl, borderWidth: layout.controlEdge, borderRadius: radius.control },
  fieldError: { borderColor: colors.destructive, borderWidth: layout.focusOutline },
  trigger: { flex: 1, minHeight: layout.fieldHeight, flexDirection: 'row', alignItems: 'center', gap: space[12],
    paddingHorizontal: space[12] },
  triggerPlain: { gap: space[4] },
  value: { flex: 1 },
  clear: { width: layout.touch, height: layout.touch, alignItems: 'center', justifyContent: 'center' },
  pressed: { opacity: 0.72 },
});
