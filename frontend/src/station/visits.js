const cycle = 46;
const driveIn = 7;
const depart = 25;
const leave = 33;
const offsets = [1, 9, 17];

export const bays = [-7, 0, 7];

export function stationVisits(seconds) {
  return offsets.map((offset, bay) => {
    const elapsed = seconds - offset;
    if (elapsed < 0) return { bay, entered: 0, exited: 0, stage: 'waiting', progress: 0 };
    const previous = Math.floor(elapsed / cycle);
    const age = elapsed % cycle;
    const counts = { bay, entered: previous + 1, exited: previous + Number(age >= leave) };
    if (age < driveIn) return { ...counts, stage: 'arriving', progress: age / driveIn };
    if (age < depart) return { ...counts, stage: 'charging', progress: 0 };
    if (age < leave) return { ...counts, stage: 'departing', progress: (age - depart) / (leave - depart) };
    return { ...counts, stage: 'waiting', progress: 0 };
  });
}
