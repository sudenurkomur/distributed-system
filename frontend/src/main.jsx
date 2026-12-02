import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

const format = (value, unit) => value == null ? '—' : `${Number(value).toLocaleString('tr-TR', {maximumFractionDigits: 2})} ${unit}`;

function Dashboard() {
  const [credential, setCredential] = useState('');
  const [token, setToken] = useState('');
  const [status, setStatus] = useState('Bağlantı bekleniyor');
  const [state, setState] = useState(null);

  useEffect(() => {
    if (!token) return;
    let socket, timer, active = true;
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
          timer = setTimeout(connect, 2500);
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

  const devices = state?.devices ?? [];
  return <main>
    <header><div><p className="eyebrow">Dağıtık Sistem Laboratuvarı</p><h1>EV Şarj İstasyonu</h1></div><p className="status" role="status">{status}</p></header>
    {!token ? <form onSubmit={event => {event.preventDefault(); setToken(credential.trim()); setCredential('');}}>
      <label htmlFor="credential">Panel erişim anahtarı</label>
      <div className="form-row"><input id="credential" value={credential} required type="password" onChange={event => setCredential(event.target.value)} /><button>Bağlan</button></div>
    </form> : <>
      <section className="summary" aria-label="İstasyon özeti">
        <div><span>Aktif tahsis</span><strong>{format(state?.station.current_kw, 'kW')}</strong></div>
        <div><span>İstasyon limiti</span><strong>{format(state?.station.capacity_kw, 'kW')}</strong></div>
        <div><span>Kayıtlı araç</span><strong>{devices.length}</strong></div>
      </section>
      <section><h2>Araç telemetrisi</h2>
        <div className="table"><table>
          <thead><tr>{['Araç', 'Durum', 'SOC', 'SOH', 'Sıcaklık', 'Tahsis', 'Kaynak'].map(label => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>{devices.map(device => <tr key={device.device_id}><th scope="row">{device.device_id}</th><td>{device.status}</td><td>{format(device.soc_percent, '%')}</td><td>{format(device.soh_percent, '%')}</td><td>{format(device.temperature_c, '°C')}</td><td>{format(device.allocated_power_kw, 'kW')}</td><td>{device.data_source}</td></tr>)}</tbody>
        </table></div>
      </section>
    </>}
  </main>;
}

createRoot(document.getElementById('root')).render(<Dashboard />);
