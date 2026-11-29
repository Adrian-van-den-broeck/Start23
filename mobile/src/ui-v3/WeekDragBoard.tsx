import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { StyleSheet, View, type LayoutChangeEvent, type StyleProp, type ViewStyle } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  LinearTransition, measure, scrollTo, useAnimatedRef, useAnimatedStyle, useFrameCallback, useScrollOffset, useSharedValue,
  withSpring, withTiming, type AnimatedRef, type EntryAnimationsValues, type LayoutAnimation, type SharedValue,
} from 'react-native-reanimated';
import { scheduleOnRN } from 'react-native-worklets';
import * as Haptics from 'expo-haptics';
import { useMotionPolicy } from '../ui-v2/motion/useMotionPolicy';
import type { CalendarDay } from '../ui-v2/utils/calendarViewModel';
import { palette } from './tokens';
import { dayIndexAt, edgeSpeed, placeWorkout, workoutDate, type WeekPlacement } from './weekDrag';

// Long enough that a scroll or a tap never picks a session up by accident.
const HOLD = 260;
const EDGE = 72;
const MAX_SCROLL = 14;
const SPRING = { damping: 22, stiffness: 260, mass: 0.9 } as const;
const LAYOUT = LinearTransition.springify().damping(24).stiffness(240);

export type DragScroll = Readonly<{
  ref: AnimatedRef<Animated.ScrollView>; offset: SharedValue<number>; content: SharedValue<number>;
  onDragging: (dragging: boolean) => void;
}>;
export type WeekDrag = Readonly<{
  // Days of the active plan week. The server still validates every move.
  dates: readonly string[];
  locked: boolean;
  onDrop: (id: string, date: string) => void;
}>;

// The calendar scroll view the board may scroll while a session is held near an edge.
export function useDragScroll() {
  const ref = useAnimatedRef<Animated.ScrollView>();
  const offset = useScrollOffset(ref);
  const content = useSharedValue(0);
  const [dragging, setDragging] = useState(false);
  const scroll = useMemo<DragScroll>(() => ({ ref, offset, content, onDragging: setDragging }), [ref, offset, content]);
  const onContentSizeChange = useCallback((_width: number, height: number) => { content.value = height; }, [content]);
  return { scroll, dragging, onContentSizeChange };
}

type Arrival = Readonly<{ id: string; top: number | null; at: number }>;
type Board = Readonly<{
  ref: AnimatedRef<Animated.View>;
  reducedMotion: boolean;
  active: SharedValue<number>; origin: SharedValue<number>; hovered: SharedValue<number>;
  dragX: SharedValue<number>; dragY: SharedValue<number>; allowed: SharedValue<boolean[]>;
  arrival: Arrival | null;
  canDrag: (id: string) => boolean;
  blocksPress: () => boolean;
  layoutDay: (index: number, event: LayoutChangeEvent) => void;
  begin: (row: AnimatedRef<Animated.View>, day: number, absoluteY: number) => boolean;
  move: (absoluteY: number, translationX: number) => void;
  release: () => Readonly<{ index: number; top: number }>;
  lifted: () => void;
  ended: () => void;
  drop: (id: string, index: number, top: number) => boolean;
}>;

const BoardContext = createContext<Board | null>(null);
const DayContext = createContext(-1);
const LandingContext = createContext(false);

// Owns one drag at a time. Everything that moves per frame stays on the UI thread;
// React only renders when a session is picked up, dropped or answered.
export function useWeekBoard(days: readonly CalendarDay[], drag: (WeekDrag & { scroll: DragScroll }) | undefined,
  movable: (id: string) => boolean) {
  const { reducedMotion } = useMotionPolicy();
  const [placement, setPlacement] = useState<WeekPlacement | null>(null);
  const [arrival, setArrival] = useState<Arrival | null>(null);
  const shown = useMemo(() => placeWorkout(days, placement), [days, placement]);
  const ref = useAnimatedRef<Animated.View>();
  const active = useSharedValue(0);
  const origin = useSharedValue(-1);
  const hovered = useSharedValue(-1);
  const dragX = useSharedValue(0);
  const dragY = useSharedValue(0);
  const finger = useSharedValue(0);
  const scrollNow = useSharedValue(0);
  const bounds = useSharedValue<number[]>([]);
  const allowed = useSharedValue<boolean[]>([]);
  const start = useSharedValue({ absoluteY: 0, boardTop: 0, rowTop: 0, scroll: 0, top: 0, bottom: 0, height: 0 });
  const layouts = useRef<number[]>([]);
  const releasedAt = useRef(0);
  const holding = useRef(false);
  const current = useRef({ days, drag, placement, movable });
  current.current = { days, drag, placement, movable };
  const scroll = drag?.scroll;
  const fallbackRef = useAnimatedRef<Animated.ScrollView>();
  const scrollRef = scroll?.ref ?? fallbackRef;
  const fallbackOffset = useSharedValue(0);
  const offset = scroll?.offset ?? fallbackOffset;
  const content = scroll?.content ?? fallbackOffset;

  const dates = drag?.dates;
  useEffect(() => { allowed.value = days.map(day => !!dates?.includes(day.date)); }, [allowed, days, dates]);
  useEffect(() => { layouts.current = layouts.current.slice(0, days.length * 2); }, [days.length]);

  // Keep the dropped session on its new day while the flow is busy with it. Once
  // the flow is free again the model is authoritative: either it shows the move,
  // or the session returns home. Clearing happens in the same effect flush as the
  // calendar refresh, so a saved move never flickers back to its old day.
  const locked = drag?.locked ?? false;
  useEffect(() => {
    if (!placement) return;
    if (workoutDate(days, placement.id) === placement.date) { setPlacement(null); return; }
    if (!locked) { setArrival({ id: placement.id, top: null, at: Date.now() }); setPlacement(null); }
  }, [days, locked, placement]);

  const update = useCallback(() => {
    'worklet';
    const at = start.value;
    const delta = finger.value - at.absoluteY + scrollNow.value - at.scroll;
    dragY.value = delta;
    const index = dayIndexAt(at.absoluteY - at.boardTop + delta, bounds.value, allowed.value);
    const next = index === origin.value ? -1 : index;
    if (next !== hovered.value) {
      hovered.value = next;
      if (next >= 0) scheduleOnRN(selection);
    }
  }, [allowed, bounds, dragY, finger, hovered, origin, scrollNow, start]);

  // Stable, so re-renders never re-register the callback; it only runs while a session is held.
  const scrollFrame = useCallback(() => {
    'worklet';
    if (!active.value) return;
    const at = start.value;
    const speed = edgeSpeed(finger.value, at.top, at.bottom, EDGE, MAX_SCROLL);
    if (!speed) return;
    const next = Math.max(0, Math.min(Math.max(0, content.value - at.height), scrollNow.value + speed));
    if (next === scrollNow.value) return;
    scrollNow.value = next;
    scrollTo(scrollRef, 0, next, false);
    update();
  }, [active, content, finger, scrollNow, scrollRef, start, update]);
  const frame = useFrameCallback(scrollFrame, false);

  // Built from stable pieces only, so parent renders do not recreate every gesture.
  const enabled = !!drag;
  const value = useMemo<Board | null>(() => !enabled || !scroll ? null : {
    ref, reducedMotion, active, origin, hovered, dragX, dragY, allowed, arrival,
    canDrag: id => !current.current.drag?.locked && !current.current.placement && current.current.movable(id),
    blocksPress: () => holding.current || Date.now() - releasedAt.current < 400,
    layoutDay: (index, event) => {
      const { y, height } = event.nativeEvent.layout;
      layouts.current[index * 2] = y;
      layouts.current[index * 2 + 1] = y + height;
      bounds.value = [...layouts.current];
    },
    begin: (row, day, absoluteY) => {
      'worklet';
      const board = measure(ref);
      const view = measure(scrollRef);
      const box = measure(row);
      if (!board || !view || !box) return false;
      start.value = { absoluteY, boardTop: board.pageY, rowTop: box.pageY, scroll: offset.value,
        top: view.pageY, bottom: view.pageY + view.height, height: view.height };
      scrollNow.value = offset.value;
      finger.value = absoluteY;
      dragX.value = 0;
      dragY.value = 0;
      origin.value = day;
      hovered.value = -1;
      active.value = 1;
      return true;
    },
    move: (absoluteY, translationX) => {
      'worklet';
      finger.value = absoluteY;
      dragX.value = reducedMotion ? 0 : Math.max(-18, Math.min(18, translationX * 0.22));
      update();
    },
    release: () => {
      'worklet';
      const at = start.value;
      const index = active.value ? hovered.value : -1;
      hovered.value = -1;
      active.value = 0;
      return { index, top: at.rowTop + finger.value - at.absoluteY };
    },
    lifted: () => {
      holding.current = true;
      scroll.onDragging(true);
      frame.setActive(true);
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => undefined);
    },
    ended: () => {
      holding.current = false;
      releasedAt.current = Date.now();
      frame.setActive(false);
      scroll.onDragging(false);
    },
    drop: (id, index, top) => {
      const latest = current.current;
      const date = latest.days[index]?.date;
      if (!latest.drag || latest.drag.locked || latest.placement || !date || !latest.drag.dates.includes(date) ||
        workoutDate(latest.days, id) === date || !latest.movable(id)) return false;
      setArrival({ id, top, at: Date.now() });
      setPlacement({ id, date });
      latest.drag.onDrop(id, date);
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => undefined);
      return true;
    },
  }, [enabled, scroll, ref, reducedMotion, active, origin, hovered, dragX, dragY, allowed, arrival, bounds, scrollRef,
    start, offset, scrollNow, finger, update, frame]);
  return { days: shown, board: value };
}

function selection() {
  void Haptics.selectionAsync().catch(() => undefined);
}

export function BoardProvider({ board, children }: { board: Board | null; children: ReactNode }) {
  return <BoardContext.Provider value={board}>{children}</BoardContext.Provider>;
}

export function BoardRoot({ testID, children }: { testID: string; children: ReactNode }) {
  const board = useContext(BoardContext);
  return board ? <Animated.View ref={board.ref} testID={testID} collapsable={false}>{children}</Animated.View>
    : <View testID={testID}>{children}</View>;
}

export function useBoardPress() {
  const board = useContext(BoardContext);
  return board ? board.blocksPress : null;
}

// A day row that lights up while a session hovers over it.
export function BoardDay({ index, testID, style, children }: { index: number; testID: string; style: StyleProp<ViewStyle>; children: ReactNode }) {
  const board = useContext(BoardContext);
  if (!board) return <View testID={testID} style={style}>{children}</View>;
  return <DropDay board={board} index={index} testID={testID} style={style}>{children}</DropDay>;
}

function DropDay({ board, index, testID, style, children }: { board: Board; index: number; testID: string; style: StyleProp<ViewStyle>; children: ReactNode }) {
  const { active, origin, hovered, allowed, reducedMotion } = board;
  const row = useAnimatedStyle(() => ({
    zIndex: active.value && origin.value === index ? 10 : 0,
    opacity: reducedMotion ? 1 : withTiming(active.value && origin.value !== index && !allowed.value[index] ? 0.45 : 1, { duration: 140 }),
  }));
  const glow = useAnimatedStyle(() => {
    const over = hovered.value === index ? 1 : 0;
    return {
      opacity: reducedMotion ? over : withTiming(over, { duration: 120 }),
      transform: [{ scale: reducedMotion ? 1 : withSpring(over ? 1 : 0.97, SPRING) }],
    };
  });
  return <Animated.View testID={testID} style={[style, row]} layout={reducedMotion ? undefined : LAYOUT}
    onLayout={event => board.layoutDay(index, event)}>
    <Animated.View pointerEvents="none" style={[styles.glow, glow]} />
    <DayContext.Provider value={index}>{children}</DayContext.Provider>
  </Animated.View>;
}

// One session with its actions. A session that just landed on a new day flies
// in from where it was let go; one whose move was not saved slides back home.
export function BoardItem({ id, testID, children }: { id: string; testID: string; children: ReactNode }) {
  const board = useContext(BoardContext);
  if (!board) return <View testID={testID}>{children}</View>;
  return <ArrivingItem board={board} id={id} testID={testID}>{children}</ArrivingItem>;
}

function ArrivingItem({ board, id, testID, children }: { board: Board; id: string; testID: string; children: ReactNode }) {
  const { reducedMotion } = board;
  // Only a fresh arrival animates; a later remount (another week, a reload) does not.
  const arrived = board.arrival?.id === id && Date.now() - board.arrival.at < 1500 ? board.arrival : null;
  const [landing] = useState(() => !!arrived && arrived.top !== null && !reducedMotion);
  const [entering] = useState(() => reducedMotion || !arrived ? undefined
    : arrived.top === null ? returning : landingAt(arrived.top));
  return <Animated.View testID={testID} entering={entering} layout={reducedMotion ? undefined : LAYOUT}>
    <LandingContext.Provider value={landing}>{children}</LandingContext.Provider>
  </Animated.View>;
}

// Wraps one session row. Hold to lift it, drag it over another day, release to move.
export function BoardSession({ id, children }: { id: string; children: ReactNode }) {
  const board = useContext(BoardContext);
  const day = useContext(DayContext);
  if (!board || day < 0) return <>{children}</>;
  return <DraggableSession board={board} day={day} id={id}>{children}</DraggableSession>;
}

function DraggableSession({ board, day, id, children }: { board: Board; day: number; id: string; children: ReactNode }) {
  const { reducedMotion, dragX, dragY } = board;
  const row = useAnimatedRef<Animated.View>();
  // A session that just landed keeps its lifted card for a moment, then settles.
  const landing = useContext(LandingContext);
  const mine = useSharedValue(0);
  const lift = useSharedValue(landing ? 1 : 0);
  useEffect(() => { if (landing) lift.value = withSpring(0, SPRING); }, [landing, lift]);
  const enabled = board.canDrag(id);

  const settle = useCallback(() => {
    'worklet';
    dragX.value = reducedMotion ? 0 : withSpring(0, SPRING);
    dragY.value = reducedMotion ? 0 : withSpring(0, SPRING, () => { 'worklet'; mine.value = 0; });
    lift.value = reducedMotion ? 0 : withSpring(0, SPRING);
    if (reducedMotion) mine.value = 0;
  }, [dragX, dragY, lift, mine, reducedMotion]);
  const commit = useCallback((index: number, top: number) => {
    if (!board.drop(id, index, top)) settle();
  }, [board, id, settle]);

  const pan = useMemo(() => Gesture.Pan().withTestId(`week-drag-${id}`).enabled(enabled).maxPointers(1)
    .activateAfterLongPress(HOLD)
    .onStart(event => {
      if (!board.begin(row, day, event.absoluteY)) return;
      mine.value = 1;
      lift.value = reducedMotion ? 1 : withSpring(1, SPRING);
      scheduleOnRN(board.lifted);
    })
    .onUpdate(event => {
      if (mine.value) board.move(event.absoluteY, event.translationX);
    })
    .onEnd((_event, success) => {
      if (!mine.value || !board.active.value) return;
      const { index, top } = board.release();
      if (success && index >= 0) scheduleOnRN(commit, index, top);
      else settle();
    })
    .onFinalize(() => {
      if (!mine.value) return;
      // A cancelled gesture never reaches onEnd; it still has to settle home.
      if (board.active.value) { board.release(); settle(); }
      scheduleOnRN(board.ended);
    }),
  [board, commit, day, enabled, id, lift, mine, reducedMotion, row, settle]);

  const motion = useAnimatedStyle(() => {
    const on = mine.value === 1;
    return {
      zIndex: on ? 2 : 0,
      transform: [
        { translateX: on ? dragX.value : 0 }, { translateY: on ? dragY.value : 0 },
        { scale: reducedMotion ? 1 : 1 + 0.035 * lift.value },
        { rotateZ: `${on && !reducedMotion ? dragX.value * 0.09 : 0}deg` },
      ],
    };
  });
  const card = useAnimatedStyle(() => ({ opacity: lift.value }));
  const slot = useAnimatedStyle(() => ({ opacity: mine.value ? withTiming(1, { duration: 120 }) : 0 }));
  return <View>
    <Animated.View pointerEvents="none" style={[styles.slot, slot]} />
    <GestureDetector gesture={pan} touchAction="pan-y">
      <Animated.View ref={row} collapsable={false} style={[styles.session, motion]}>
        <Animated.View pointerEvents="none" style={[styles.card, card]} />
        {children}
      </Animated.View>
    </GestureDetector>
  </View>;
}

// Flies the landed session from where it was let go into its slot on the new day.
function landingAt(top: number) {
  return (values: EntryAnimationsValues): LayoutAnimation => {
    'worklet';
    return {
      initialValues: { transform: [{ translateY: top - values.targetGlobalOriginY }] },
      animations: { transform: [{ translateY: withSpring(0, SPRING) }] },
    };
  };
}

// A move that was not saved slides its session gently back home.
function returning(_values: EntryAnimationsValues): LayoutAnimation {
  'worklet';
  return {
    initialValues: { opacity: 0, transform: [{ translateY: -10 }, { scale: 0.97 }] },
    animations: {
      opacity: withTiming(1, { duration: 180 }),
      transform: [{ translateY: withSpring(0, SPRING) }, { scale: withSpring(1, SPRING) }],
    },
  };
}

const fill = { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 } as const;
const styles = StyleSheet.create({
  glow: { ...fill, margin: 4, borderRadius: 16, backgroundColor: palette.primarySoft,
    borderWidth: 1.5, borderColor: palette.primary },
  session: { marginHorizontal: -8, paddingHorizontal: 8, paddingVertical: 4, marginVertical: -4, borderRadius: 14 },
  card: { ...fill, borderRadius: 14, backgroundColor: palette.surface,
    boxShadow: '0 10px 24px rgba(16, 46, 34, 0.22)' },
  slot: { ...fill, marginHorizontal: -8, marginVertical: -4, borderRadius: 14,
    borderWidth: 1.5, borderStyle: 'dashed', borderColor: palette.borderControl },
});
