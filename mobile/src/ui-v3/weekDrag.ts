import type { CalendarDay } from '../ui-v2/utils/calendarViewModel';

// A dropped session waits here until the server answers. It is presentation
// only: the plan, its revision and the calendar rows stay owned by the flow.
export type WeekPlacement = Readonly<{ id: string; date: string }>;

// Shows a dropped session on its new day while the move is checked or saved.
export function placeWorkout(days: readonly CalendarDay[], placement: WeekPlacement | null): readonly CalendarDay[] {
  if (!placement) return days;
  const from = days.findIndex(day => day.workouts.some(workout => workout.id === placement.id));
  const to = days.findIndex(day => day.date === placement.date);
  if (from < 0 || to < 0 || from === to) return days;
  const moving = days[from].workouts.find(workout => workout.id === placement.id)!;
  return days.map((day, index) => index === from ? { ...day, workouts: day.workouts.filter(workout => workout.id !== placement.id) }
    : index === to ? { ...day, workouts: [...day.workouts, moving] } : day);
}

export function workoutDate(days: readonly CalendarDay[], id: string) {
  return days.find(day => day.workouts.some(workout => workout.id === id))?.date ?? null;
}

// Day rows as [top, bottom, top, bottom, ...] in board coordinates.
export function dayIndexAt(y: number, bounds: readonly number[], allowed: readonly boolean[]) {
  'worklet';
  for (let index = 0; index * 2 + 1 < bounds.length; index += 1) {
    if (y >= bounds[index * 2] && y < bounds[index * 2 + 1]) return allowed[index] ? index : -1;
  }
  return -1;
}

// Scroll speed in points per frame when the finger nears the top or bottom edge.
export function edgeSpeed(y: number, top: number, bottom: number, edge: number, max: number) {
  'worklet';
  if (bottom - top <= edge * 2) return 0;
  if (y < top + edge) return -max * Math.min(1, (top + edge - y) / edge);
  if (y > bottom - edge) return max * Math.min(1, (y - (bottom - edge)) / edge);
  return 0;
}
