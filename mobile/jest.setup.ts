import 'react-native-gesture-handler/jestSetup';

jest.mock('expo-haptics', () => ({
  ImpactFeedbackStyle: { Light: 'light' },
  NotificationFeedbackType: { Success: 'success' },
  impactAsync: jest.fn(async () => undefined),
  notificationAsync: jest.fn(async () => undefined),
  selectionAsync: jest.fn(async () => undefined),
}));

jest.mock('react-native-reanimated', () => {
  const ReactNative = jest.requireActual('react-native');
  const React = jest.requireActual('react');
  const transition = {
    damping: () => transition,
    mass: () => transition,
    springify: () => transition,
    stiffness: () => transition,
  };
  return {
    __esModule: true,
    default: {
      View: ReactNative.View,
      Text: ReactNative.Text,
      ScrollView: ReactNative.ScrollView,
      createAnimatedComponent: (component: unknown) => component,
    },
    LinearTransition: transition,
    Easing: ReactNative.Easing,
    cancelAnimation: jest.fn(),
    interpolateColor: (
      _value: number,
      _input: number[],
      output: string[],
    ) => output[0],
    useEvent: (callback: unknown) => callback,
    // Jest lays nothing out. Every measured view sits at the window origin.
    measure: () => ({ x: 0, y: 0, width: 360, height: 800, pageX: 0, pageY: 0 }),
    scrollTo: jest.fn(),
    useAnimatedRef: () => React.useState(() => ({ current: null }))[0],
    useFrameCallback: () => React.useState(() => ({ setActive: jest.fn(), isActive: false, callbackId: -1 }))[0],
    useScrollOffset: () => React.useState(() => ({ value: 0 }))[0],
    useAnimatedStyle: (factory: () => unknown) => factory(),
    useReducedMotion: () => true,
    // Stable across renders, like the real shared value.
    useSharedValue: (value: unknown) => React.useState(() => ({ value }))[0],
    withDelay: (_delay: number, value: unknown) => value,
    withSpring: (value: unknown) => value,
    withTiming: (value: unknown) => value,
    withSequence: (...values: unknown[]) => values[values.length - 1],
  };
});

// Jest has no native worklet VM. Deliver the completed gesture on the test thread.
jest.mock('react-native-worklets', () => ({
  scheduleOnRN: (callback: (...args: unknown[]) => void, ...args: unknown[]) => callback(...args),
}));
