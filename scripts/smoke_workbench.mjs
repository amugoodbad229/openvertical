/** Check the built server or Vite dev proxy without running a solver. */
import assert from 'node:assert/strict';

const base = new URL(process.argv[2] ?? 'http://127.0.0.1:8000');
const request = async (path, method = 'GET') => {
  const res = await fetch(new URL(path, base), { method, signal: AbortSignal.timeout(10000) });
  assert.ok(res.ok, `${path}: HTTP ${res.status}`);
  return res;
};
const read = async (path) => (await request(path)).json();

assert.match(await (await request('/')).text(), /OpenVertical/);
assert.ok(Array.isArray(await read('/api/runs')));
assert.ok(typeof (await read('/api/system')).gpu_name === 'string');

const artifact = '/artifacts/';
const replay = await read(artifact + 'string_world_ui/index.json');
assert.equal(replay.simulations.length, 4);
for (const sim of replay.simulations) {
  const folder = artifact + 'string_world_ui/';
  for (const index of [0, sim.frames - 1]) {
    await request(folder + sim.frame_pattern.replace('{index:03d}', String(index).padStart(3, '0')), 'HEAD');
  }
  await request(folder + sim.id + '/replay.gif', 'HEAD');
}
const mounting = await read(artifact + 'mounting_tab/study.json');
assert.ok(mounting.geometry.volume_mm3 > 0);
for (const name of ['mounting_tab.glb', 'mounting_tab.step', 'fea.png', 'airflow.png', 'magnetics.png']) {
  await request(artifact + 'mounting_tab/' + name, 'HEAD');
}
const grille = await read(artifact + 'grille_study/study.json');
assert.equal(grille.cases.length, 2);
for (const name of ['cad.png', 'velocity.png', ...grille.cases.map((item) => item.file)]) {
  await request(artifact + 'grille_study/' + name, 'HEAD');
}
const pcb = await read(artifact + 'pcb_filter/summary.json');
assert.equal(pcb.after_route.unconnected_items, 0);
await request(artifact + 'pcb_filter/dual_rc_project.zip', 'HEAD');
await request(artifact + 'pcb_filter/routed.svg', 'HEAD');
const sand = await read(artifact + 'granular_study/summary.json');
assert.equal(sand.frame_count, 96);
await request(artifact + 'granular_study/replay.mp4', 'HEAD');
const contact = await read(artifact + 'newton_contact/summary.json');
assert.ok(contact.passed && contact.trace.length > 0);
const report = await read(artifact + 'verification_report.json');
assert.ok(report.checks.length > 0);

const socketUrl = new URL('/ws/stream', base);
socketUrl.protocol = base.protocol === 'https:' ? 'wss:' : 'ws:';
await new Promise((resolve, reject) => {
  const socket = new WebSocket(socketUrl);
  const timer = setTimeout(() => {
    socket.close();
    reject(new Error('WebSocket did not provide a ledger within 5 seconds'));
  }, 5000);
  socket.addEventListener('error', () => {
    clearTimeout(timer);
    reject(new Error('Could not connect to ' + socketUrl));
  }, { once: true });
  socket.addEventListener('message', (event) => {
    clearTimeout(timer);
    socket.close();
    try {
      const ledger = JSON.parse(event.data);
      assert.equal(ledger.type, 'ledger_update');
      assert.ok(Array.isArray(ledger.runs));
      resolve();
    } catch (error) {
      reject(error);
    }
  }, { once: true });
});

console.log(`PASS ${base.origin} · UI, API, replays, CAD/CFD, PCB, granular and contact artifacts, verification, WebSocket`);
