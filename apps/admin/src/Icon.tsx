const paths = {
  overview: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  document: 'M6 2h8l5 5v15H5V2h1 M13 2v6h6 M9 12h6 M9 16h5',
  history: 'M3 11a9 9 0 1 1 2.6 7.4 M3 5v6h6 M12 7v5l3.2 2',
  time: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v5l3 2',
  database: 'M4 6a8 3 0 1 1 16 0 8 3 0 1 1-16 0 M4 6v12a8 3 0 0 0 16 0V6 M4 12a8 3 0 0 0 16 0',
  refresh: 'M20 10a8.2 8.2 0 0 0-14-3L3 10m0-6v6h6 M4 14a8.2 8.2 0 0 0 14 3l3-3m0 6v-6h-6',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  check: 'm5 12 4 4L19 6',
  warning: 'M12 3 2 21h20L12 3z M12 10v4m0 3v.2',
  expand: 'm6 9 6 6 6-6',
  close: 'm6 6 12 12M6 18 18 6',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6',
  exit: 'M14 5h6v14h-6M4 12h12M9 7l-5 5 5 5',
};

export function Icon({ name, size = 18 }: { name: keyof typeof paths; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}
