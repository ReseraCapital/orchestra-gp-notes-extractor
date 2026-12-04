// App mark: stacked report pages with a rising trend line (GP letters -> insight).
export function Logo({ size = 36 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-label="GP Notes Extractor" role="img">
      <defs>
        <linearGradient id="logo-bg" x1="0" y1="0" x2="40" y2="40" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#6366f1" />
          <stop offset="1" stopColor="#7c3aed" />
        </linearGradient>
      </defs>
      <rect width="40" height="40" rx="10" fill="url(#logo-bg)" />
      {/* back pages */}
      <rect x="14" y="8" width="16" height="20" rx="2.5" fill="#fff" fillOpacity="0.28" />
      <rect x="11.5" y="10.5" width="16" height="20" rx="2.5" fill="#fff" fillOpacity="0.5" />
      {/* front page */}
      <rect x="9" y="13" width="16" height="20" rx="2.5" fill="#fff" />
      {/* trend line */}
      <path d="M12 28.5 L15.5 24.5 L18.5 26.5 L22.5 20" fill="none" stroke="#6d28d9" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="22.5" cy="20" r="1.6" fill="#6d28d9" />
      {/* text lines */}
      <path d="M12 16.5h7" stroke="#c4b5fd" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}
