import React, { useEffect, useState } from 'react';

async function read(token, url, options = {}) {
  const result = await fetch(url, {
    ...options,
    headers: { Authorization: `Bearer ${token}`, ...options.headers },
  });
  if (!result.ok) {
    const data = await result.json();
    throw Error(typeof data.detail === 'string' ? data.detail : 'İstek tamamlanamadı');
  }
  return result.json();
}

export function SecurityInventory({ token }: Readonly<{ token: string }>) {
  const [reports, setReports] = useState([]);
  const [report, setReport] = useState(null);
  const [error, setError] = useState('');
  const [subnet, setSubnet] = useState('');
  const [upload, setUpload] = useState(null);
  const [busy, setBusy] = useState(false);

  const refresh = () => read(token, '/api/v1/security/scans').then(setReports);
  useEffect(() => {
    refresh().catch(failure => setError(failure.message));
  }, [token]);

  async function open(id) {
    setError('');
    try {
      setReport(await read(token, `/api/v1/security/scans/${id}`));
    } catch (failure) {
      setError(failure.message);
    }
  }

  async function refreshListeners() {
    setError('');
    setBusy(true);
    try {
      const job = await read(token, '/api/v1/security/inventory/refresh', { method: 'POST' });
      for (let attempt = 0; attempt < 30; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        const result = await read(token, `/api/v1/experiments/${job.experiment_id}`);
        if (result.status === 'FAILED') throw Error('Envanter alınamadı');
        if (result.status === 'COMPLETED') {
          await refresh();
          if (result.parameters.reports?.length) await open(result.parameters.reports[0].scan_id);
          return;
        }
      }
      setError('Envanter hâlâ sırada. Rapor geçmişi daha sonra güncellenecek.');
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  async function submit(event) {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      const query = new URLSearchParams({ target_subnet: subnet.trim() });
      const result = await read(token, `/api/v1/security/scans/import?${query}`, {
        method: 'POST', headers: { 'Content-Type': 'application/xml' }, body: upload,
      });
      await refresh();
      await open(result.scan_id);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <section>
    <h2>Güvenlik envanteri</h2>
    <button disabled={busy} onClick={refreshListeners}>Yerel Docker envanterini yenile</button>
    <form onSubmit={submit} className="inventory-form">
      <label htmlFor="subnet">İzinli laboratuvar ağı (IPv4 CIDR)</label>
      <input id="subnet" value={subnet} onChange={event => setSubnet(event.target.value)} required />
      <label htmlFor="report">Nmap XML raporu</label>
      <input id="report" type="file" accept=".xml,application/xml,text/xml" required onChange={event => setUpload(event.target.files[0])} />
      <button disabled={busy || !upload}>{busy ? 'İçe aktarılıyor…' : 'Raporu içe aktar'}</button>
    </form>
    {error && <p role="alert">{error}</p>}
    <h3>Rapor geçmişi</h3>
    {reports.length === 0 ? <p>Henüz rapor yok.</p> : <ul>{reports.map(item =>
      <li key={item.scan_id}><button type="button" onClick={() => open(item.scan_id)}>
        {item.target_subnet} · {new Date(item.started_at).toLocaleString('tr-TR')}
      </button></li>)}</ul>}
    {report && <div className="table">
      <table><thead><tr><th>Host</th><th>Port</th><th>Servis</th><th>Beklenti</th></tr></thead>
        <tbody>{report.findings.map(item => <tr key={`${item.host}/${item.port}/${item.protocol}`}>
          <td>{item.host}</td><td>{item.port}/{item.protocol}</td><td>{item.service}</td>
          <td>{item.expected ? 'Beklenen' : 'İncele'}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </section>;
}

export function ModelStatus({ token }: Readonly<{ token: string }>) {
  const [model, setModel] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    read(token, '/api/v1/model/status', { signal: controller.signal }).then(setModel)
      .catch(failure => { if (failure.name !== 'AbortError') setError(failure.message); });
    return () => controller.abort();
  }, [token]);

  return <section>
    <h2>Batarya sağlığı modeli</h2>
    {error && <p role="alert">{error}</p>}
    {model && <dl>
      <dt>Çalışma modu</dt><dd>{model.inference_mode}</dd>
      <dt>Model sürümü</dt><dd>{model.model_version ?? '—'}</dd>
      <dt>Veri kaynağı</dt><dd>{model.dataset_source ?? '—'}</dd>
      {model.metrics && <><dt>MAE</dt><dd>{model.metrics.mae.toFixed(2)} yüzde puanı</dd></>}
    </dl>}
  </section>;
}
