import React from "react";

// Keep identical to apps/china/web/frontend/public/favicon.svg and the marketing site's favicon.
export function BrandMark({ size = 32 }) {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg viewBox="0 0 32 32" width={size} height={size}>
        <path d="M16.2 7.2C15.6 4.3 17 2.2 19.8 1.4" fill="none" stroke="#3f9142" strokeWidth="2.4" strokeLinecap="round" />
        <rect x="2" y="7" width="28" height="24" rx="7.5" fill="#0b0b0c" />
        <path d="M9.5 7.6c2.2-2.6 10.8-2.6 13 0-2.2 1.9-10.8 1.9-13 0z" fill="#3f9142" />
        <rect x="7.5" y="13" width="17" height="3" rx="1.5" fill="#ffffff" />
        <rect x="7.5" y="18.3" width="10.5" height="3" rx="1.5" fill="#d6b36d" />
        <rect x="19.5" y="18.3" width="5" height="3" rx="1.5" fill="#ffffff" />
        <rect x="7.5" y="23.6" width="13" height="3" rx="1.5" fill="#ffffff" />
      </svg>
    </span>
  );
}
