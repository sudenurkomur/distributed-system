import { useEffect, useState } from 'react';

export function useStationStream() {
  const [stream, setStream] = useState({ enabled: false, stations: [] });
  useEffect(() => {
    const controller = new AbortController();
    let timer;

    async function poll() {
      try {
        const response = await fetch('/api/v1/stations/live', { signal: controller.signal, cache: 'no-store' });
        if (!response.ok) throw Error('Station stream unavailable');
        const data = await response.json();
        if (!controller.signal.aborted) setStream(data);
        if (!data.enabled) return;
      } catch {
        if (!controller.signal.aborted) setStream(previous => ({ ...previous, stations: [] }));
      }
      if (!controller.signal.aborted) timer = window.setTimeout(poll, 1000);
    }

    poll();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, []);
  return stream;
}
