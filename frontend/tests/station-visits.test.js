import { expect, test } from 'vitest';
import { stationVisits } from '../src/station/visits.js';

test('records a visit only at the entrance and an exit only once the car leaves', () => {
  expect(stationVisits(0).every(visit => visit.stage === 'waiting')).toBe(true);
  expect(stationVisits(1)[0]).toMatchObject({ stage: 'arriving', entered: 1, exited: 0, progress: 0 });
  expect(stationVisits(8)[0]).toMatchObject({ stage: 'charging', entered: 1, exited: 0 });
  expect(stationVisits(26)[0]).toMatchObject({ stage: 'departing', entered: 1, exited: 0, progress: 0 });
  expect(stationVisits(34)[0]).toMatchObject({ stage: 'waiting', entered: 1, exited: 1 });
  expect(stationVisits(47)[0]).toMatchObject({ stage: 'arriving', entered: 2, exited: 1 });
});

test('staggered arrivals fit the three bays and preserve the occupancy balance', () => {
  expect(stationVisits(24).map(visit => visit.stage)).toEqual(['charging', 'charging', 'charging']);
  for (let time = 0; time <= 180; time += 0.5) {
    const visitors = stationVisits(time);
    expect(visitors.reduce((sum, visit) => sum + visit.entered - visit.exited, 0))
      .toBe(visitors.filter(visit => visit.stage !== 'waiting').length);
  }
});
