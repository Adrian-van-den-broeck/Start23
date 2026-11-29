import type { CalendarDay } from '../ui-v2/utils/calendarViewModel';
import type { WorkoutSummaryViewModel } from '../ui-v2/utils/workoutSummaryViewModel';
import { dayIndexAt, edgeSpeed, placeWorkout, workoutDate } from './weekDrag';

const summary = {} as WorkoutSummaryViewModel;
const day = (date: string, ids: string[] = []): CalendarDay => ({
  date, selected: false, today: false, inMonth: true, restDays: [], workouts: ids.map(id => ({ id, summary })),
});
const week = [day('2026-10-05', ['a', 'b']), day('2026-10-06'), day('2026-10-07', ['c'])];

test('a placement shows the session on its new day, last, and leaves every other day untouched', () => {
  const placed = placeWorkout(week, { id: 'a', date: '2026-10-07' });
  expect(placed.map(item => item.workouts.map(workout => workout.id))).toEqual([['b'], [], ['c', 'a']]);
  expect(placed[1]).toBe(week[1]);
  expect(workoutDate(placed, 'a')).toBe('2026-10-07');
});

test('a placement that names an unknown session, an unknown day or the same day changes nothing', () => {
  expect(placeWorkout(week, null)).toBe(week);
  expect(placeWorkout(week, { id: 'missing', date: '2026-10-06' })).toBe(week);
  expect(placeWorkout(week, { id: 'a', date: '2026-10-20' })).toBe(week);
  expect(placeWorkout(week, { id: 'a', date: '2026-10-05' })).toBe(week);
});

test('only an allowed day under the finger is a drop target', () => {
  const bounds = [0, 100, 100, 180, 180, 300];
  expect(dayIndexAt(50, bounds, [true, true, true])).toBe(0);
  expect(dayIndexAt(100, bounds, [true, true, true])).toBe(1);
  expect(dayIndexAt(299, bounds, [true, true, true])).toBe(2);
  expect(dayIndexAt(120, bounds, [true, false, true])).toBe(-1);
  expect(dayIndexAt(-1, bounds, [true, true, true])).toBe(-1);
  expect(dayIndexAt(300, bounds, [true, true, true])).toBe(-1);
});

test('the board scrolls faster the closer the finger is to an edge, and never in the middle', () => {
  expect(edgeSpeed(400, 0, 800, 72, 14)).toBe(0);
  expect(edgeSpeed(36, 0, 800, 72, 14)).toBe(-7);
  expect(edgeSpeed(0, 0, 800, 72, 14)).toBe(-14);
  expect(edgeSpeed(800, 0, 800, 72, 14)).toBe(14);
  expect(edgeSpeed(900, 0, 800, 72, 14)).toBe(14);
  expect(edgeSpeed(10, 0, 100, 72, 14)).toBe(0);
});
