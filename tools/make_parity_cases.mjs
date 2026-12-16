// Makes tests/planner_cases.json: random days planned by the app's TypeScript planner.
// tests/test_planner_parity.py then checks that core/planner.py gives exactly the same plans.
//
// Run it again whenever scheduler.ts changes (needs Node 22.6+ for TypeScript files):
//   node tools/make_parity_cases.mjs "<path to the app repo>/apps/mobile/src/scheduler.ts"
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL, fileURLToPath } from 'node:url';

const schedulerPath = process.argv[2];
if (!schedulerPath) throw new Error('Give the path to scheduler.ts');
const { optimizeDay, defaults } = await import(pathToFileURL(path.resolve(schedulerPath)).href);

// A small seeded random generator, so the same cases come out every time.
let seed = 20261216;
const rand = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const pick = (list) => list[Math.floor(rand() * list.length)];
const maybe = (chance, value) => (rand() < chance ? value() : undefined);
const rating = () => pick([null, 1, 2, 3, 4, 5]);
const quarter = (lo, hi) => lo + 15 * Math.floor(rand() * ((hi - lo) / 15 + 1));

function randomDay(n) {
  const tasks = [];
  const count = 1 + Math.floor(rand() * 9); // 1–9 tasks: up to 7 uses the full search, 8+ the quick one
  for (let i = 1; i <= count; i++) {
    const fixed = rand() < 0.3;
    const start = quarter(420, 1080);
    const end = Math.min(1260, start + pick([30, 60, 90, 120, 180, 300, 480, 720]));
    const t = { id: 't' + i, name: 'Task ' + i, start, end, fixed };
    if (!fixed) t.duration = pick([undefined, 0, 15, 20, 25, 30, 45, 50, 60, 75, 90, 100, 120]);
    t.done = maybe(0.1, () => true);
    t.energy = maybe(0.8, () => pick([1, 2, 3, 4, 5]));
    t.sensory = maybe(0.8, () => pick([1, 2, 3, 4, 5]));
    t.urgency = maybe(0.8, rating);
    t.importance = maybe(0.8, rating);
    t.commitment = maybe(0.8, rating);
    for (const k of Object.keys(t)) if (t[k] === undefined) delete t[k];
    tasks.push(t);
  }
  return { name: 'random ' + n, tasks, now: pick([0, 0, quarter(480, 1080) + 1]), prefs: { ...defaults, cap: pick([10, 15, 20]) } };
}

const practiceDay = {
  name: 'practice day (scripts/try-plan.ts)',
  tasks: [
    { id: 'class', name: 'CS2113 Tutorial', start: 600, end: 660, fixed: true, energy: 3, sensory: 4 },
    { id: 'study', name: 'Study session', start: 480, end: 1200, duration: 90, fixed: false, urgency: 5, importance: 5, commitment: 4, energy: 4, sensory: 2 },
    { id: 'slides', name: 'Review slides', start: 480, end: 600, duration: 45, fixed: false, urgency: 4, importance: 3, commitment: 3, energy: 2, sensory: 1 },
    { id: 'read', name: 'Read chapter 3', start: 480, end: 1200, duration: 20, fixed: false, energy: 2, sensory: 1 },
  ],
  now: 0,
  prefs: { ...defaults },
};

const summary = (r) => ({
  slots: r.slots.map((s) => ({ id: s.task.id, start: s.start, end: s.end, reason: s.reason })),
  missed: r.missed.map((m) => ({ id: m.task.id, reason: m.reason })),
  rounds: r.rounds.map((x) => ({ id: x.task.id, start: x.start, len: x.len, pause: x.pause })),
  energy: r.energy, score: r.score, penalty: r.penalty, close: r.close,
});

const cases = [practiceDay, ...Array.from({ length: 300 }, (_, i) => randomDay(i + 1))].map((c) => ({
  ...c,
  expected: summary(optimizeDay(structuredClone(c.tasks), c.now, c.prefs)),
}));

const out = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'tests', 'planner_cases.json');
fs.writeFileSync(out, JSON.stringify(cases, null, 1) + '\n');
console.log(`Wrote ${cases.length} cases to ${out}`);
