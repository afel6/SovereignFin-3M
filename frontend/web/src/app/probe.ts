// The page's data mode: GitHub Pages and a page opened from disk ask nothing; any other address asks its /health once.
import { useEffect, useState } from 'react';
import { FROM_DISK, probeHealth, type Probe } from '@/lib/source';

const OFFLINE: Probe = { mode: 'recorded', health: null };

/** A page opened from disk or served by GitHub Pages has no server behind it, so it shows the snapshot at once. */
const NO_SERVER_HOST_END = '.github.io';
function hasNoServer(): boolean {
  const { protocol, hostname } = window.location;
  return protocol === FROM_DISK || hostname.endsWith(NO_SERVER_HOST_END);
}

/** Asks the page's own address for /health once; a reply that lands after cleanup is ignored. */
export function useProbe(): Probe | null {
  const [probe, setProbe] = useState<Probe | null>(() => (hasNoServer() ? OFFLINE : null));
  useEffect(() => {
    if (hasNoServer()) return undefined;
    let live = true;
    probeHealth().then(
      (p) => { if (live) setProbe(p); },
      () => { if (live) setProbe(OFFLINE); },
    );
    return () => { live = false; };
  }, []);
  return probe;
}
