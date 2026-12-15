import React, { useEffect, useRef, useState } from 'react';
import { stationVisits } from './visits.js';
import { useStationStream } from './useStationStream.js';
import './station.css';

const labels = {
  arriving: 'İstasyona giriyor', charging: 'Şarj noktasında',
  departing: 'İstasyondan çıkıyor', waiting: 'İstasyon dışında',
};

const number = new Intl.NumberFormat('tr-TR', { maximumFractionDigits: 1 });

export function StationSimulation({ appliedPower }) {
  const host = useRef(null);
  const live = useRef(null);
  const stream = useStationStream();
  const [selectedId, setSelectedId] = useState('');
  const station = stream.stations.find(item => item.station_id === selectedId) ?? stream.stations[0];

  useEffect(() => {
    live.current = stream.enabled ? { visits: station?.visits ?? [], received: performance.now() } : null;
  }, [stream.enabled, station]);
  const clock = useRef({ since: performance.now(), elapsed: 0, speed: 1 });
  const [speed, setSpeed] = useState(1);
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState('');

  function elapsed() {
    const { since, elapsed: previous, speed: multiplier } = clock.current;
    return previous + (performance.now() - since) * multiplier / 1000;
  }

  function setPlayback(multiplier, reset = false) {
    clock.current = { since: performance.now(), elapsed: reset ? 0 : elapsed(), speed: multiplier };
    setSeconds(clock.current.elapsed);
    setSpeed(multiplier);
  }

  useEffect(() => {
    const ticker = window.setInterval(() => setSeconds(elapsed()), 150);
    return () => window.clearInterval(ticker);
  }, []);

  useEffect(() => {
    let active = true;
    let dispose;
    import('./scene.js').then(({ createStationScene }) => {
      if (active) {
        dispose = createStationScene(host.current, elapsed, setError, () => interpolateVisits(live.current));
      }
    }).catch(() => {
      if (active) setError('Bu tarayıcıda 3B görünüm başlatılamadı.');
    });
    return () => {
      active = false;
      dispose?.();
    };
  }, []);

  const visits = stream.enabled ? station?.visits ?? [] : stationVisits(seconds);
  const entered = visits.reduce((total, visit) => total + visit.entered, 0);
  const exited = visits.reduce((total, visit) => total + visit.exited, 0);
  const docked = visits.filter(visit => visit.stage === 'charging').length;
  const pending = stream.enabled && !station;
  const ingress = station?.entered ?? entered;
  const egress = station?.exited ?? exited;
  const power = stream.enabled ? station?.simulated_power_kw : appliedPower;

  return <section className="simulation" aria-labelledby="station-simulation">
    <header className="simulation-header">
      <div>
        <h2 id="station-simulation">Canlı istasyon simülasyonu</h2>
        {stream.enabled
          ? <p>Veriler Kafka üzerinden beslenen ortak istasyon simülasyonundan geliyor.</p>
          : <p>Araç hareketleri ve ziyaret sayaçları bu simülasyon oturumuna aittir. PLC gücü canlı telemetriden gelir.</p>}
      </div>
      {renderControls({ stream, pending, station, setSelectedId, speed, setPlayback })}
    </header>
    {renderStats({ pending, ingress, egress, station, docked, stream, power })}
    <figure className="station-figure">
      <div className="station-scene" ref={host} role="img" aria-label="Giriş yolu, üç şarj noktası ve çıkış yolu olan 3B istasyon" />
      {error && <p className="station-scene-error" role="status">{error} Sayaçlar ve araç durumları güncellenmeye devam eder.</p>}
      <figcaption><span>← Giriş yolu</span><span>Şarj noktaları 01–03</span><span>Çıkış yolu →</span></figcaption>
    </figure>
    <ul className="simulation-vehicles" aria-label="Simüle araç durumları">
      {visits.map(({ bay, stage, vehicle_id }) => <li key={bay} className={'simulation-vehicle vehicle-' + bay}>
        <span className="vehicle-marker" aria-hidden="true" />
        <div><strong>{vehicle_id ?? `EV-0${bay + 1}`}</strong><span>{labels[stage]}</span></div>
      </li>)}
    </ul>
  </section>;
}


function interpolateVisits(frame) {
  if (frame === null) return null;
  const seconds = (performance.now() - frame.received) / 1000;
  return frame.visits.map(visit => {
    const duration = { arriving: 7, departing: 8 }[visit.stage];
    if (!duration) return visit;
    return { ...visit, progress: Math.min(1, visit.progress + seconds / duration) };
  });
}


function renderControls({ stream, pending, station, setSelectedId, speed, setPlayback }) {
  return stream.enabled ? <div className="simulation-controls">
        <label htmlFor="live-station">İstasyon</label>
        <select id="live-station" value={station?.station_id ?? ''} disabled={pending}
                onChange={event => setSelectedId(event.target.value)}>
          {pending && <option value="">Akış bekleniyor</option>}
          {stream.stations.map(item => <option key={item.station_id} value={item.station_id}>
            {item.station_id} · {item.entered - item.exited} araç içeride
          </option>)}
        </select>
      </div> : <div className="simulation-controls" aria-label="Simülasyon kontrolleri">
        <button type="button" onClick={() => setPlayback(speed ? 0 : 1)}>{speed ? 'Duraklat' : 'Devam et'}</button>
        <label htmlFor="simulation-speed">Hız</label>
        <select id="simulation-speed" value={speed || 1} onChange={event => setPlayback(Number(event.target.value))}>
          <option value="1">1×</option><option value="2">2×</option><option value="4">4×</option>
        </select>
        <button type="button" onClick={() => setPlayback(speed, true)}>Sıfırla</button>
      </div>;
}

function renderStats({ pending, ingress, egress, station, docked, stream, power }) {
  return <dl className="simulation-stats">
      <div><dt>Giren araç</dt><dd>{pending ? '—' : ingress}</dd></div>
      <div><dt>Çıkan araç</dt><dd>{pending ? '—' : egress}</dd></div>
      <div><dt>İstasyon içinde</dt><dd>{pending ? '—' : ingress - egress}</dd></div>
      <div><dt>Şarj noktasında</dt><dd>{pending ? '—' : station?.charging ?? docked}<small> / {station?.capacity ?? 3}</small></dd></div>
      <div><dt>{stream.enabled ? 'Simüle şarj gücü' : 'Canlı PLC gücü'}</dt><dd>{power == null ? '—' : number.format(power)}<small> kW</small></dd></div>
    </dl>;
}
