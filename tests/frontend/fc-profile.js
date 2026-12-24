import * as fc from 'fast-check';

/**
 * The run settings of the `fast-check` model tests, picked by `CK_FC_PROFILE`, as
 * `CK_HYPOTHESIS_PROFILE` picks them for the Python property tests
 * (tests/unit/hypothesis_profiles.py).
 *
 * - `ci` (default): a fixed seed, so each run checks the same cases. A red run is the
 *   same red on a rerun.
 * - `long`: a new random seed and many runs. Run it by hand to search for a new defect:
 *   `CK_FC_PROFILE=long npx vitest run <file>`. A failure prints its seed and path.
 * - `stryker`: a fixed seed and few runs, so each mutant stays below the Stryker timeout.
 *   `ci/test-mutation-frontend.sh` exports it.
 *
 * A test that passes its own `numRuns` keeps it in every profile.
 */
export const PROFILES = {
  ci: { seed: 20261129, numRuns: 200 },
  long: { numRuns: 5000 },
  stryker: { seed: 20261129, numRuns: 40 },
};

export function profileName(env = process.env) {
  const name = env.CK_FC_PROFILE || 'ci';
  if (!Object.hasOwn(PROFILES, name)) {
    throw new Error(`Unknown CK_FC_PROFILE: ${name}. Use 1 of ${Object.keys(PROFILES).join(', ')}.`);
  }
  return name;
}

fc.configureGlobal(PROFILES[profileName()]);
