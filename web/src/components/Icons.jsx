/** Line icons drawn inline: the venue may have no internet, and state must never rest on colour alone. */
const PATHS = {
  calm: <><circle cx="12" cy="12" r="9.5" /><path d="M7.5 12.4l3.1 3.1 6-6.6" /></>,
  watch: <><path d="M12 3L22 20.5H2z" /><path d="M12 9.5v5M12 17.4v.1" /></>,
  alert: <><path d="M7.9 2h8.2L22 7.9v8.2L16.1 22H7.9L2 16.1V7.9z" fill="currentColor" /><path className="cut" d="M12 6.6v6.4M12 16.8v.1" /></>,
  ack: <><rect x="2.5" y="2.5" width="19" height="19" rx="2" /><path d="M6.6 12.4l3.6 3.6 7.2-8" /></>,
  none: <><circle cx="12" cy="12" r="9.5" strokeDasharray="4.2 3.2" /><path d="M8 12h8" /></>,
  face: <><circle cx="12" cy="12" r="9.5" /><path d="M7 8.4l3 1M17 8.4l-3 1M8.6 12v.1M15.4 12v.1M8.6 17c1.8-1.9 5-1.9 6.8 0" /></>,
  sound: <path d="M3 10v4M7.5 6.5v11M12 3v18M16.5 7.5v9M21 10v4" />,
  movement: <><path d="M2.5 8.5c3-4 6.500-4 9.500 0s6.500 4 9.500 0M2.500 16c3-4 6.500-4 9.500 0s6.500 4 9.500 0" /></>,
  pulse: <path d="M2 13h5l2.500-7 4.500 13 3-8.500 1.200 2.500H22" />,
  heart: <path d="M12 20.500C5.500 16 2.500 12.600 2.500 8.800A4.800 4.800 0 0 1 12 7.200a4.800 4.800 0 0 1 9.500 1.600c0 3.800-3 7.200-9.500 11.700z" fill="currentColor" />,
  play: <path d="M7 4.500l12 7.500-12 7.500z" fill="currentColor" />,
};

export default function Icon({ name, className = "", svgRef }) {
  return (
    <svg ref={svgRef} className={`icon ${className}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{PATHS[name]}</svg>
  );
}
