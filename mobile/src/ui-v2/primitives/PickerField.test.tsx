import { render } from '@testing-library/react-native';
import { StyleSheet, type StyleProp, type ViewStyle } from 'react-native';
import type { ReactElement } from 'react';

import { layout, typography } from '../tokens';
import { Input } from './Input';
import { PickerField } from './PickerField';

const Native = jest.requireActual<typeof import('react-native')>('react-native');
afterEach(() => jest.restoreAllMocks());

type Node = string | { props: { style?: StyleProp<ViewStyle> }; children: Node[] | null };

// Icon discs are decorative and carry no label, so count them by their fixed size.
function iconDiscs(node: Node | Node[] | null): number {
  if (node === null || typeof node === 'string') return 0;
  if (Array.isArray(node)) return node.reduce((total, child) => total + iconDiscs(child), 0);
  const style = StyleSheet.flatten(node.props.style);
  const own = style?.width === layout.iconDisc.field && style?.height === layout.iconDisc.field ? 1 : 0;
  return own + iconDiscs(node.children);
}

async function discsIn(ui: ReactElement) {
  const view = await render(ui);
  const count = iconDiscs(view.toJSON() as unknown as Node | null);
  await view.unmount();
  return count;
}

const picker = <PickerField label="Geboortedatum" display="8 oktober 1990" placeholder="Datum kiezen"
  spokenValue="8 oktober 1990" openHint="Open" onOpen={() => undefined} icon="calendar" />;
const input = <Input label="Voornaam" value="Alex" icon="profile" />;

test('a chosen value reads in the same type as a typed value beside it', async () => {
  const view = await render(<>{input}{picker}</>);
  const typed = StyleSheet.flatten(view.getByDisplayValue('Alex').props.style);
  const chosen = StyleSheet.flatten(view.getByText('8 oktober 1990').props.style);
  for (const key of ['fontSize', 'lineHeight', 'fontWeight'] as const) {
    expect(chosen[key]).toBe(typography.body[key]);
    expect(typed[key]).toBe(typography.body[key]);
  }
  expect(chosen.fontVariant).toBeUndefined();
});

test('the picker shows its icon wherever an input would, including narrow screens and large text', async () => {
  for (const [width, fontScale] of [[393, 1], [320, 1], [393, 1.5], [393, 2]]) {
    jest.spyOn(Native, 'useWindowDimensions').mockReturnValue({ width, height: 829, fontScale, scale: 1 });
    expect(await discsIn(picker)).toBe(await discsIn(input));
  }
  jest.spyOn(Native, 'useWindowDimensions').mockReturnValue({ width: 393, height: 829, fontScale: 1, scale: 1 });
  expect(await discsIn(picker)).toBe(1);
});
