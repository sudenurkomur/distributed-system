// @vitest-environment jsdom
import { act } from 'react';
import { beforeAll, beforeEach, afterEach, expect, test, vi } from 'vitest';

vi.mock('../src/station/scene.js', () => ({ createStationScene: () => () => {} }));

const device = {
  device_id: 'EV-01', status: 'ONLINE', soc_percent: 30, soh_percent: 91,
  temperature_c: 28, requested_power_kw: 12, allocated_power_kw: 10,
  applied_power_kw: 9, data_source: 'SYNTHETIC_DEMO',
};
const snapshot = { devices: [device], station: { current_kw: 10, applied_kw: 9, capacity_kw: 30 } };
const scanId = 'report-1';
const scan = { scan_id: scanId, target_subnet: '172.20.0.0/24', started_at: '2026-01-01T00:00:00Z' };
const sockets = [];
let fetchRequest;

class LabSocket {
  constructor(url) {
    this.url = url;
    this.send = vi.fn();
    sockets.push(this);
  }
  close() {}
  receive(data) { this.onmessage({ data: JSON.stringify(data) }); }
}

function reply(data, status = 200) {
  return { ok: status < 400, status, json: async () => data };
}

function button(text) {
  const found = [...document.querySelectorAll('button')].find(node => node.textContent === text);
  expect(found, text).toBeDefined();
  return found;
}

async function click(label) {
  await act(async () => button(label).click());
}

async function setInput(selector, value) {
  const input = document.querySelector(selector);
  const prototype = input.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  await act(async () => {
    Object.getOwnPropertyDescriptor(prototype, 'value').set.call(input, value);
    input.dispatchEvent(new Event(input.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }));
  });
}

async function signIn(role) {
  await setInput('#username', role);
  await setInput('#password', 'demo access');
  await click('Giriş yap');
  const socket = sockets.at(-1);
  socket.onopen();
  expect(socket.send).toHaveBeenCalledWith('demo-session');
  return socket;
}

beforeAll(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
});

beforeEach(async () => {
  vi.resetModules();
  sockets.length = 0;
  document.body.innerHTML = '<div id="root"></div>';
  vi.stubGlobal('WebSocket', LabSocket);
  fetchRequest = vi.fn(async path => {
    if (path === '/api/v1/stations/live') return reply({ enabled: false, stations: [] });
    if (path === '/api/v1/login') return reply({ role: 'admin', access_token: 'demo-session' });
    if (path.includes('/telemetry')) return reply([{ time: '2026-01-01T00:00:00Z', voltage_v: 3.6, current_a: 2, temperature_c: 25 }]);
    if (path.endsWith('/baseline/start')) return reply({ samples_ms: [1.2, 2.1] });
    if (path.endsWith('/fog/start')) return reply({ experiment_id: 'fog-job' }, 202);
    if (path.endsWith('/fog-job')) return reply({ status: 'COMPLETED', parameters: { restored: true } });
    if (path.endsWith('/model/status')) return reply({ inference_mode: 'MODEL_ESTIMATE', model_version: 'v1', dataset_source: 'NASA', metrics: { mae: 1.2 } });
    if (path.endsWith('/security/scans')) return reply([scan]);
    if (path.endsWith('/security/inventory/refresh')) return reply({ experiment_id: 'inventory-job' }, 202);
    if (path.endsWith('/inventory-job')) return reply({ status: 'COMPLETED', parameters: { reports: [scan] } });
    if (path.includes('/scans/import')) return reply({ scan_id: scanId }, 201);
    if (path.endsWith(scanId)) return reply({ findings: [{ host: '172.20.0.3', port: 8883, protocol: 'tcp', service: 'mqtts', expected: true }] });
    throw Error(path);
  });
  vi.stubGlobal('fetch', fetchRequest);
  await act(async () => { await import('../src/main.jsx'); });
});

afterEach(async () => {
  const logout = [...document.querySelectorAll('button')].find(node => node.textContent === 'Oturumu kapat');
  if (logout) await act(async () => logout.click());
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test('renders live telemetry, history and an invalid session', async () => {
  await setInput('#credential', 'demo-key');
  await click('Bağlan');
  const socket = sockets[0];
  await act(async () => socket.receive({ error: 'database offline' }));
  expect(document.querySelector('output').textContent).toContain('erişilemiyor');
  await act(async () => socket.receive(snapshot));
  expect(document.querySelector('output').textContent).toBe('Canlı');
  await click('EV-01');
  expect(document.body.textContent).toContain('EV-01 geçmişi');
  expect(document.body.textContent).toContain('3,6 V');
  await act(async () => socket.onclose({ code: 1008 }));
  expect(document.querySelector('output').textContent).toBe('Erişim anahtarı geçersiz');
});

test('runs baseline and queued experiments through the panel', async () => {
  await signIn('operator');
  await click('Deneyler');
  await click('Ölçümü başlat');
  expect(document.body.textContent).toContain('Veritabanı RTT');
  await setInput('#scenario', 'fog');
  await click('Ölçümü başlat');
  expect(document.body.textContent).toContain('Deney tamamlandı');
});

test('renders model metadata and refreshes and imports the security inventory', async () => {
  vi.useFakeTimers();
  await signIn('admin');
  await click('SOH modeli');
  expect(document.body.textContent).toContain('NASA');
  await click('Güvenlik');
  expect(document.body.textContent).toContain(scan.target_subnet);
  await click('Yerel Docker envanterini yenile');
  await act(async () => vi.advanceTimersByTimeAsync(2000));
  expect(document.body.textContent).toContain('mqtts');
  await setInput('#subnet', scan.target_subnet);
  const fileInput = document.querySelector('#report');
  Object.defineProperty(fileInput, 'files', { value: [new File(['<nmaprun/>'], 'report.xml')] });
  await act(async () => fileInput.dispatchEvent(new Event('change', { bubbles: true })));
  expect(button('Raporu içe aktar').disabled).toBe(false);
  await act(async () => fileInput.form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })));
  expect(fetchRequest).toHaveBeenCalledWith(expect.stringContaining('/scans/import?'), expect.objectContaining({ method: 'POST' }));
});

test('reports login throttling and rejected logins', async () => {
  await setInput('#username', 'viewer');
  await setInput('#password', 'invalid');
  fetchRequest.mockResolvedValueOnce(reply({}, 429)).mockResolvedValueOnce(reply({}, 401));
  await click('Giriş yap');
  expect(document.querySelector('output').textContent).toContain('Bir dakika');
  await click('Giriş yap');
  expect(document.querySelector('output').textContent).toContain('geçersiz');
});

test('opens the station simulation without credentials and advances its visit counters', async () => {
  vi.useFakeTimers();
  await click('3B Simülasyon');
  expect(document.querySelector('#station-simulation').textContent).toBe('Canlı istasyon simülasyonu');
  const stats = () => [...document.querySelectorAll('.simulation-stats dd')].slice(0, 3).map(node => node.textContent);
  expect(stats()).toEqual(['0', '0', '0']);
  await act(async () => vi.advanceTimersByTimeAsync(18000));
  expect(stats()).toEqual(['3', '0', '3']);
  await click('Duraklat');
  await act(async () => vi.advanceTimersByTimeAsync(24000));
  expect(stats()).toEqual(['3', '0', '3']);
  await click('Devam et');
  await setInput('#simulation-speed', '4');
  await act(async () => vi.advanceTimersByTimeAsync(4500));
  expect(stats()).toEqual(['3', '1', '2']);
  await click('Sıfırla');
  expect(stats()).toEqual(['0', '0', '0']);
  await click('İstasyon');
});


test('switches between Kafka stations and displays server-side occupancy', async () => {
  const makeStation = (stationId, entered, exited) => ({
    station_id: stationId, entered, exited, charging: 1, capacity: 3, simulated_power_kw: 7,
    visits: [{ bay: 0, vehicle_id: stationId + '-EV-01', stage: 'charging', progress: 0 }],
  });
  fetchRequest.mockResolvedValueOnce(reply({
    enabled: true, stations: [makeStation('IST-01', 9, 7), makeStation('IST-02', 8, 7)],
  }));
  await click('3B Simülasyon');
  const stats = () => [...document.querySelectorAll('.simulation-stats dd')].slice(0, 3).map(node => node.textContent);
  expect(stats()).toEqual(['9', '7', '2']);
  await setInput('#live-station', 'IST-02');
  expect(stats()).toEqual(['8', '7', '1']);
  expect(document.body.textContent).toContain('IST-02-EV-01');
  await click('İstasyon');
});
