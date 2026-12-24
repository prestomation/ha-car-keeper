// The fast-check profile of tests/frontend/fc-profile.js. vitest.config.js loads it
// before each test file, so the global settings here are the settings of every model test.
import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { PROFILES, profileName } from './fc-profile.js';

describe('fast-check profile', () => {
  it('picks ci when CK_FC_PROFILE is not set', () => {
    expect(profileName({})).toBe('ci');
    expect(profileName({ CK_FC_PROFILE: '' })).toBe('ci');
  });

  it('picks each named profile', () => {
    for (const name of Object.keys(PROFILES)) expect(profileName({ CK_FC_PROFILE: name })).toBe(name);
  });

  it('refuses an unknown profile', () => {
    expect(() => profileName({ CK_FC_PROFILE: 'fast' })).toThrow(
      'Unknown CK_FC_PROFILE: fast. Use 1 of ci, long, stryker.',
    );
    expect(() => profileName({ CK_FC_PROFILE: 'toString' })).toThrow('Unknown CK_FC_PROFILE: toString.');
  });

  it('gives ci and stryker a fixed seed, and long a random one', () => {
    expect(PROFILES.ci.seed).toBe(PROFILES.stryker.seed);
    expect(Number.isInteger(PROFILES.ci.seed)).toBe(true);
    expect(PROFILES.long).not.toHaveProperty('seed');
    expect(PROFILES.stryker.numRuns).toBeLessThan(PROFILES.ci.numRuns);
    expect(PROFILES.ci.numRuns).toBeLessThan(PROFILES.long.numRuns);
  });

  it('is the global setting of this run', () => {
    expect(fc.readConfigureGlobal()).toEqual(PROFILES[profileName()]);
  });
});
