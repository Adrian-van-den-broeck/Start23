import type { Discipline } from '../api/types';
import { runtimeLanguage } from '../i18n/runtime';

/**
 * Distances are stored in whole metres for every discipline. Athletes see and
 * type swim distances in metres and bike and run distances in kilometres.
 */
export type DistanceUnit = 'meters' | 'kilometers';

export function distanceUnit(discipline: Discipline): DistanceUnit {
  return discipline === 'swim' ? 'meters' : 'kilometers';
}

function localeFor(language: 'nl' | 'en'): string {
  return language === 'nl' ? 'nl-NL' : 'en-GB';
}

/** Display amount without unit, e.g. "1500" (swim) or "21,1" (run, Dutch). */
export function distanceAmount(meters: number, discipline: Discipline, language: 'nl' | 'en' = runtimeLanguage()): string {
  return distanceUnit(discipline) === 'meters'
    ? String(meters)
    : (meters / 1000).toLocaleString(localeFor(language), { maximumFractionDigits: 1 });
}

/** Short display text with unit, e.g. "1500 m" or "10 km". */
export function formatDistance(meters: number, discipline: Discipline, language: 'nl' | 'en' = runtimeLanguage()): string {
  const amount = distanceAmount(meters, discipline, language);
  return distanceUnit(discipline) === 'meters' ? `${amount} m` : `${amount} km`;
}

/** Spoken text for screen readers, e.g. "1500 meter" or "10 kilometers". */
export function formatDistanceSpoken(meters: number, discipline: Discipline, language: 'nl' | 'en' = runtimeLanguage()): string {
  const amount = distanceAmount(meters, discipline, language);
  if (distanceUnit(discipline) === 'meters') return `${amount} ${language === 'nl' ? 'meter' : 'meters'}`;
  return `${amount} ${language === 'nl' ? 'kilometer' : 'kilometers'}`;
}

/** Prefill an input field from stored metres, in the unit the athlete types. */
export function distanceInputValue(meters: number | null | undefined, discipline: Discipline, language: 'nl' | 'en' = runtimeLanguage()): string {
  if (meters === null || meters === undefined) return '';
  if (distanceUnit(discipline) === 'meters') return String(meters);
  const kilometers = String(meters / 1000);
  return language === 'nl' ? kilometers.replace('.', ',') : kilometers;
}

/**
 * Parse what the athlete typed into whole metres.
 *
 * Swim accepts whole metres. Bike and run accept kilometres with at most three
 * decimals, written with a comma or a point. Returns null for anything else.
 */
export function parseDistanceInput(value: string, discipline: Discipline): number | null {
  const trimmed = value.trim();
  if (distanceUnit(discipline) === 'meters') {
    if (!/^\d+$/.test(trimmed)) return null;
    const meters = Number(trimmed);
    return Number.isSafeInteger(meters) && meters > 0 ? meters : null;
  }
  if (!/^\d+([.,]\d{1,3})?$/.test(trimmed)) return null;
  const meters = Math.round(Number(trimmed.replace(',', '.')) * 1000);
  return Number.isSafeInteger(meters) && meters > 0 ? meters : null;
}
