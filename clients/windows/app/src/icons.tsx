// Source: clients/macos/Sources/AirflowUI/Icons/Icon.swift.
// SVG implements the same 24-point path grammar as VectorPath.swift.
const paths = {
  chevronDown: [["path","M6 9l6 6 6-6"]],
  chevronRight: [["path","M9 6l6 6-6 6"]],
  search: [["circle",11.0,11.0,6.0],["path","M20 20l-4.5-4.5"]],
  check: [["path","M5 12.5l4.5 4.5L19 7.5"]],
  warning: [["path","M12 4l9 15.5H3z"],["path","M12 10v4.5M12 17v.2"]],
  failure: [["circle",12.0,12.0,9.0],["path","M12 7.5v5.5M12 16.5v.5"]],
  stop: [["rect",6.0,6.0,12.0,12.0,2.5]],
  pointer: [["path","M5 3l14 8-6 2-2 6z"]],
  microphone: [["rect",9.0,3.0,6.0,11.0,3.0],["path","M5 11a7 7 0 0 0 14 0M12 18v3"]],
  keyboard: [["rect",3.0,7.0,18.0,11.0,2.5],["path","M7 11h.2M11 11h.2M15 11h.2M8 14.5h8"]],
  display: [["rect",3.5,5.0,17.0,11.5,2.0],["path","M9 20h6M12 16.5V20"]],
  lock: [["rect",5.0,11.0,14.0,9.0,2.5],["path","M8 11V8a4 4 0 0 1 8 0v3"]],
  shield: [["path","M12 3l7 3v5.5c0 4.5-3 7.6-7 9.5-4-1.9-7-5-7-9.5V6z"]],
  eye: [["path","M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"],["circle",12.0,12.0,2.8]],
  sliders: [["path","M4 7h10M18 7h2M4 17h4M12 17h8"],["circle",16.0,7.0,2.0],["circle",10.0,17.0,2.0]],
  person: [["circle",12.0,8.5,3.5],["path","M5 20c.8-3.6 3.6-5.5 7-5.5s6.2 1.9 7 5.5"]],
  note: [["path","M6 4h9l4 4v12H6z"],["path","M15 4v4h4M9 12.5h7M9 16h5"]],
  routine: [["path","M5 9a7 7 0 0 1 12-3l2 2M19 4v4h-4M19 15a7 7 0 0 1-12 3l-2-2M5 20v-4h4"]],
  book: [["path","M12 6.5c-2-1.5-4.5-2-7.5-2v13c3 0 5.5.5 7.5 2 2-1.5 4.5-2 7.5-2v-13c-3 0-5.5.5-7.5 2zM12 6.5v13"]],
  cursor: [["path","M6 4l11 6.5-4.6 1.4 2.8 5-2 1.1-2.8-5L7 16.5z"]],
  sparkles: [["path","M12 4l1.8 4.6L18.5 10l-4.7 1.4L12 16l-1.8-4.6L5.5 10l4.7-1.4z"],["path","M18 15.5l.8 1.9 1.9.6-1.9.6-.8 1.9-.8-1.9-1.9-.6 1.9-.6z"]],
  plug: [["path","M9 3v5M15 3v5M7 8h10v4a5 5 0 0 1-10 0zM12 17v4"]],
  waveform: [["path","M4 12h1.5M8 8v8M11.5 5v14M15 9v6M18.5 11v2"]],
  box: [["path","M12 3l8 4.5v9L12 21l-8-4.5v-9z"],["path","M4 7.5l8 4.5 8-4.5M12 12v9"]],
  chart: [["path","M5 20V10M10.5 20V5M16 20v-7M21 20H3"]],
  about: [["circle",12.0,12.0,8.5],["path","M12 11v5.5M12 7.6v.2"]],
} as const;

export type IconName = keyof typeof paths;
export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {paths[name].map((shape, index) => {
      switch (shape[0]) {
        case "path": return <path key={index} d={shape[1]} />;
        case "circle": return <circle key={index} cx={shape[1]} cy={shape[2]} r={shape[3]} />;
        case "rect": return <rect key={index} x={shape[1]} y={shape[2]} width={shape[3]} height={shape[4]} rx={shape[5]} />;
      }
    })}
  </svg>;
}
