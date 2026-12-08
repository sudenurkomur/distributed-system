import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
import { StationSimulation } from './station/StationSimulation.jsx';
import { ModelStatus, SecurityInventory } from './AccessScreens.tsx';

const format = (value, unit) => value == null ? '—' : `${Number(value).toLocaleString('tr-TR', {maximumFractionDigits: 2})} ${unit}`;

function useExperiments(token) {
  const [experiment, setExperiment] = useState('');
  const [scenario, setScenario] = useState('baseline');
  const [experimentId, setExperimentId] = useState(null);
  const [experimentBusy, setExperimentBusy] = useState(false);

  async function runExperiment() {
    setExperiment('Ölçülüyor…');
    setExperimentBusy(true);
    try {
      const response = await fetch(`/api/v1/experiments/${scenario}/start`, {
        method: 'POST',
        headers: {Authorization: `Bearer ${token}`},
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.detail || 'Ölçüm tamamlanamadı');
      if (response.status === 202) {
        setExperiment('Deney sırada');
        setExperimentId(result.experiment_id);
        return;
      }
      setExperimentBusy(false);
      setExperiment(`Veritabanı RTT: ${result.samples_ms.map(value => format(value, 'ms')).join(' · ')}`);
    } catch (error) {
      setExperiment(error.message);
      setExperimentBusy(false);
    }
  }

  useEffect(() => {
    if (!experimentId || !token) return;
    let active = true;
    let timer;
    async function update() {
      try {
        const response = await fetch(`/api/v1/experiments/${experimentId}`, {
          headers: {Authorization: `Bearer ${token}`},
        });
        if (!response.ok) throw Error('Deney bilgisi geçici olarak alınamıyor');
        const job = await response.json();
        if (!active) return;
        if (['COMPLETED', 'FAILED'].includes(job.status)) {
          setExperiment(job.status === 'COMPLETED' ? `Deney tamamlandı. ${JSON.stringify(job.parameters)}` : 'Deney başarısız');
          setExperimentBusy(false);
          setExperimentId(null);
          return;
        }
        setExperiment(job.status === 'RUNNING' ? 'Deney çalışıyor…' : 'Deney sırada');
      } catch {
        if (active) setExperiment('Deney bilgisi güncelleniyor…');
      }
      if (active) timer = setTimeout(update, 2000);
    }
    update();
    return () => {active = false; clearTimeout(timer);};
  }, [experimentId, token]);

  return {experiment, scenario, setScenario, experimentBusy, runExperiment};
}

function renderExperiments({experiment, scenario, setScenario, experimentBusy, runExperiment}) {
  return <section>
      <h2>Laboratuvar deneyleri</h2>
      <label htmlFor="scenario">Senaryo</label>{' '}
      <select id="scenario" value={scenario} onChange={event => setScenario(event.target.value)} disabled={experimentBusy}>
        <option value="baseline">Veritabanı RTT</option>
        <option value="fog">Fog kesintisi</option>
        <option value="broker">MQTT broker kesintisi</option>
        <option value="edge">Edge-01 kesintisi</option>
        <option value="database">Veritabanı kesintisi</option>
        {[50, 100, 250].map(ms => <option key={ms} value={`delay-${ms}`}>Gecikme {ms} ms</option>)}
        <option value="jitter">Jitter 20 ms</option>
        <option value="loss-1">Paket kaybı %1</option>
        <option value="loss-5">Paket kaybı %5</option>
      </select>{' '}
      <button onClick={runExperiment} disabled={experimentBusy}>Ölçümü başlat</button>
      <p aria-live="polite">{experiment}</p>
    </section>;
}

function Dashboard() {
  const [credential, setCredential] = useState('');
  const [token, setToken] = useState('');
  const [status, setStatus] = useState('Bağlantı bekleniyor');
  const [state, setState] = useState(null);
  const [role, setRole] = useState('viewer');
  const [account, setAccount] = useState({username: '', password: ''});
  const [selected, setSelected] = useState(null);
  const [history, setHistory] = useState(null);
  const experiments = useExperiments(token);
  const [view, setView] = useState(() =>
    new URLSearchParams(window.location.search).get('view') === 'simulation' ? 'simulation' : 'station'
  );

  async function login(event) {
    event.preventDefault();
    try {
      const response = await fetch('/api/v1/login', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(account),
      });
      if (!response.ok) {
        setStatus(response.status === 429 ? 'Bir dakika sonra tekrar dene' : 'Kullanıcı adı veya parola geçersiz');
        return;
      }
      const session = await response.json();
      setRole(session.role);
      setToken(session.access_token);
      setAccount({username: '', password: ''});
    } catch {
      setStatus('Giriş servisine ulaşılamadı');
    }
  }

  async function loadDevice(id) {
    setSelected(id);
    setHistory(null);
    try {
      const response = await fetch(`/api/v1/devices/${id}/telemetry?limit=10`, {
        headers: {Authorization: `Bearer ${token}`},
      });
      if (!response.ok) throw Error('request failed');
      setHistory(await response.json());
    } catch {
      setHistory([]);
    }
  }

  useEffect(() => {
    if (!token) return;
    let socket, timer, active = true, wait = 1000;
    const connect = () => {
      if (!active) return;
      setStatus('Bağlanıyor');
      const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
      socket = new WebSocket(`${scheme}//${location.host}/api/v1/ws`);
      socket.onopen = () => socket.send(token);
      socket.onmessage = ({data}) => {
        const result = JSON.parse(data);
        if (result.error) {
          setStatus('Veritabanı geçici olarak erişilemiyor');
          return;
        }
        setState(result);
        wait = 1000;
        setStatus('Canlı');
      };
      socket.onclose = ({code}) => {
        if (!active) return;
        setState(null);
        if (code === 1008) {
          setStatus('Erişim anahtarı geçersiz');
          setToken('');
        } else {
          setStatus('Bağlantı kesildi');
          timer = setTimeout(connect, wait);
          wait = Math.min(15000, wait * 2);
        }
      };
    };
    connect();
    return () => {
      active = false;
      clearTimeout(timer);
      socket?.close();
    };
  }, [token]);

  return <main>
    <header><div><p className="eyebrow">Dağıtık Sistem Laboratuvarı</p><h1>EV Şarj İstasyonu</h1></div><output className="status">{status}</output></header>
    <nav aria-label="Proje ekranları">
      <button type="button" aria-pressed={view === 'station'} onClick={() => setView('station')}>İstasyon</button>
      <button type="button" aria-pressed={view === 'simulation'} onClick={() => setView('simulation')}>3B Simülasyon</button>
      <a href="/grafana" target="_blank" rel="noreferrer">Grafana</a>
      {token && <button aria-pressed={view === 'model'} onClick={() => setView('model')}>SOH modeli</button>}
      {token && role === 'admin' && <button aria-pressed={view === 'security'} onClick={() => setView('security')}>Güvenlik</button>}
      {token && ['admin', 'operator'].includes(role) && <button aria-pressed={view === 'experiments'} onClick={() => setView('experiments')}>Deneyler</button>}
      {token && <button type="button" onClick={() => {setToken(''); setState(null); setRole('viewer'); setView('station'); setStatus('Bağlantı bekleniyor');}}>Oturumu kapat</button>}
    </nav>
    {view === 'simulation' && <StationSimulation appliedPower={state?.station?.applied_kw} />}
    {!token && view !== 'simulation' && <div className="login-options">
      <form onSubmit={event => {event.preventDefault(); setRole('viewer'); setToken(credential.trim()); setCredential('');}}>
        <label htmlFor="credential">Panel erişim anahtarı</label>
        <div className="form-row"><input id="credential" value={credential} required type="password" onChange={event => setCredential(event.target.value)} /><button>Bağlan</button></div>
      </form>
      <form onSubmit={login}>
        <label htmlFor="username">Kullanıcı adı</label>
        <input id="username" autoComplete="username" required value={account.username} onChange={event => setAccount({...account, username: event.target.value})} />
        <label htmlFor="password">Parola</label>
        <input id="password" autoComplete="current-password" required type="password" value={account.password} onChange={event => setAccount({...account, password: event.target.value})} />
        <button>Giriş yap</button>
      </form>
    </div>}
    {token && view !== 'simulation' && renderDashboardView({view, token, experiments, state, selected, history, loadDevice})}
  </main>;
}

function renderDashboardView({view, token, experiments, state, selected, history, loadDevice}) {
  switch (view) {
    case 'security':
      return <SecurityInventory token={token} />;
    case 'model':
      return <ModelStatus token={token} />;
    case 'experiments':
      return renderExperiments(experiments);
    default:
      return renderStationView({state, selected, history, loadDevice});
  }
}

function renderStationView({state, selected, history, loadDevice}) {
  const devices = state?.devices ?? [];
  return <>
      <section className="summary" aria-label="İstasyon özeti">
        <div><span>Aktif tahsis</span><strong>{format(state?.station.current_kw, 'kW')}</strong></div>
        <div><span>PLC uygulanan güç</span><strong>{format(state?.station.applied_kw, 'kW')}</strong></div>
        <div><span>İstasyon limiti</span><strong>{format(state?.station.capacity_kw, 'kW')}</strong></div>
        <div><span>Kayıtlı araç</span><strong>{devices.length}</strong></div>
      </section>
      <section><h2>Araç telemetrisi</h2>
        <div className="table"><table>
          <thead><tr>{['Araç', 'Durum', 'SOC', 'SOH', 'Sıcaklık', 'Talep', 'Tahsis', 'Uygulanan', 'Kaynak'].map(label => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>{devices.map(device => <tr key={device.device_id}><th scope="row"><button className="device-link" onClick={() => loadDevice(device.device_id)}>{device.device_id}</button></th><td>{device.status}</td><td>{format(device.soc_percent, '%')}</td><td>{format(device.soh_percent, '%')}</td><td>{format(device.temperature_c, '°C')}</td><td>{format(device.requested_power_kw, 'kW')}</td><td>{format(device.allocated_power_kw, 'kW')}</td><td>{format(device.applied_power_kw, 'kW')}</td><td>{device.data_source}</td></tr>)}</tbody>
        </table></div>
      </section>
      {selected && <section className="details">
        <h2>{selected} geçmişi</h2>
        {renderDeviceHistory(history)}
      </section>}
    </>;
}

function renderDeviceHistory(history) {
  if (history === null) return <p>Yükleniyor…</p>;
  if (history.length === 0) return <p>Kayıt bulunamadı.</p>;
  return <div className="table"><table>
          <thead><tr><th>Zaman</th><th>Voltaj</th><th>Akım</th><th>Sıcaklık</th></tr></thead>
          <tbody>{history.map(row => <tr key={row.time}><td>{new Date(row.time).toLocaleTimeString('tr-TR')}</td><td>{format(row.voltage_v,'V')}</td><td>{format(row.current_a,'A')}</td><td>{format(row.temperature_c,'°C')}</td></tr>)}</tbody>
        </table></div>;
}

createRoot(document.getElementById('root')).render(<Dashboard />);
