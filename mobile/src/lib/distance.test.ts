import {
  distanceInputValue,
  distanceUnit,
  formatDistance,
  formatDistanceSpoken,
  parseDistanceInput,
} from './distance';

describe('distance per discipline', () => {
  it('uses metres for swim and kilometres for bike and run', () => {
    expect(distanceUnit('swim')).toBe('meters');
    expect(distanceUnit('bike')).toBe('kilometers');
    expect(distanceUnit('run')).toBe('kilometers');
  });

  it('formats stored metres in the athlete unit', () => {
    expect(formatDistance(1500, 'swim', 'nl')).toBe('1500 m');
    expect(formatDistance(10_000, 'run', 'nl')).toBe('10 km');
    expect(formatDistance(21_097, 'run', 'nl')).toBe('21,1 km');
    expect(formatDistance(21_097, 'run', 'en')).toBe('21.1 km');
    expect(formatDistance(90_000, 'bike', 'en')).toBe('90 km');
  });

  it('spells out the unit for screen readers', () => {
    expect(formatDistanceSpoken(400, 'swim', 'nl')).toBe('400 meter');
    expect(formatDistanceSpoken(5000, 'run', 'en')).toBe('5 kilometers');
  });

  it('parses swim input as whole metres', () => {
    expect(parseDistanceInput('1500', 'swim')).toBe(1500);
    expect(parseDistanceInput('1,5', 'swim')).toBeNull();
    expect(parseDistanceInput('0', 'swim')).toBeNull();
  });

  it('parses bike and run input as kilometres with comma or point', () => {
    expect(parseDistanceInput('10', 'run')).toBe(10_000);
    expect(parseDistanceInput('42,195', 'run')).toBe(42_195);
    expect(parseDistanceInput('21.1', 'run')).toBe(21_100);
    expect(parseDistanceInput(' 90 ', 'bike')).toBe(90_000);
    expect(parseDistanceInput('10,1234', 'run')).toBeNull();
    expect(parseDistanceInput('0', 'bike')).toBeNull();
    expect(parseDistanceInput('abc', 'run')).toBeNull();
  });

  it('prefills inputs in the unit the athlete types', () => {
    expect(distanceInputValue(1500, 'swim', 'nl')).toBe('1500');
    expect(distanceInputValue(42_195, 'run', 'nl')).toBe('42,195');
    expect(distanceInputValue(42_195, 'run', 'en')).toBe('42.195');
    expect(distanceInputValue(null, 'bike', 'nl')).toBe('');
  });
});
