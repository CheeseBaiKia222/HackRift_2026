// Concept demo: routes use percentage coordinates in the supplied floor plans.
const venueMaps = [
  {id: 'level1', name: 'Level 1', image: 'monitoring/nightclub_floorplan.png',
    route: [[20,23],[35,23],[65,23],[70,48],[50,52],[20,52]]},
  {id: 'level2', name: 'Level 2', image: 'monitoring/nightclub_floorplan_level2.png',
    route: [[26,24],[50,24],[73,24],[73,65],[50,67],[26,65]]},
  {id: 'carpark', name: 'Car park', image: 'monitoring/nightclub_carpark.png',
    route: [[18,22],[78,22],[78,47],[18,47]]},
];

function patronLocation(patron, minute) {
  const map = venueMaps[(patron.id - 1) % venueMaps.length];
  const segments = map.route.map((a, index) => {
    const b = map.route[(index + 1) % map.route.length];
    return {a, b, length: Math.hypot(b[0] - a[0], b[1] - a[1])};
  });
  const length = segments.reduce((sum, segment) => sum + segment.length, 0);
  let distance = ((minute * .8 + patron.id * 23) % length + length) % length;
  for (const segment of segments) {
    if (distance <= segment.length) {
      const fraction = distance / segment.length;
      return {map, x: segment.a[0] + (segment.b[0] - segment.a[0]) * fraction,
        y: segment.a[1] + (segment.b[1] - segment.a[1]) * fraction};
    }
    distance -= segment.length;
  }
}

// Bounds match the standard parking rectangles in the 2000 × 1280 source image.
const parkingBays = [
  {row:'A', x:400, y:112, count:18}, {row:'B', x:400, y:348, count:18},
  {row:'C', x:400, y:444, count:18}, {row:'D', x:400, y:680, count:18},
  {row:'E', x:400, y:776, count:18}, {row:'F', x:520, y:1032, count:16},
].flatMap(row => Array.from({length:row.count}, (_, index) => ({
  id:row.row + String(index + 1).padStart(2, '0'),
  x:(row.x + index * 60 + 3) / 20, y:(row.y + 3) / 12.8,
  width:54 / 20, height:90 / 12.8,
})));

function parkingLots(guests) {
  const ordered = [...guests].sort((a,b) => a.id - b.id);
  // Older demo APIs have no bay field; retain their original guest order for stable bays.
  const assignments = new Map(ordered.map((g,index) => [g.id,
    g.parking_bay === undefined ? parkingBays[index]?.id : g.parking_bay]));
  return parkingBays.map(bay => {
    const guest = ordered.find(g => g.status !== 'released' && assignments.get(g.id) === bay.id);
    const state = !guest ? 'open' : guest.status === 'monitoring' ? 'in_use' : 'locked';
    return {...bay, guest, state};
  });
}
