// Which actions of the user are in flight, as a pure state machine. A second tap on the
// same control, before the first call and its read are done, starts nothing: 2 fast taps
// on Done make 1 service record. Each control has its own key, so Done on another job
// starts at once. Nothing here reads the DOM or the network.

/** The keys of the actions in flight. */
export type Flights = readonly string[];

export type FlightEvent = { type: 'start' | 'end'; key: string };

export interface FlightStep {
  flights: Flights;
  /** The caller runs the action. It is false for an action that is in flight. */
  runs: boolean;
}

/** The next state. An action starts only if the same one is not in flight. */
export function flightStep(flights: Flights, event: FlightEvent): FlightStep {
  const { type, key } = event;
  if (type === 'end') return { flights: flights.filter((k) => k !== key), runs: false };
  if (flights.includes(key)) return { flights, runs: false };
  return { flights: [...flights, key], runs: true };
}

/** Runs 1 action of each key at a time. */
export class InFlight {
  private _flights: Flights = [];

  /** Run *action*, or do nothing while the action of *key* runs. An error also ends it. */
  async run<T>(key: string, action: () => Promise<T>): Promise<T | undefined> {
    const { flights, runs } = flightStep(this._flights, { type: 'start', key });
    this._flights = flights;
    if (!runs) return undefined;
    try {
      return await action();
    } finally {
      this._flights = flightStep(this._flights, { type: 'end', key }).flights;
    }
  }
}
