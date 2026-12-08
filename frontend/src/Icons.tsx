import { ReactNode } from "react";

function Svg({ children, size = 18 }: { children: ReactNode; size?: number }) {
  return (
    <svg
      className="icon"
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
      {children}
    </svg>
  );
}

export function SearchIcon() {
  return (
    <Svg>
      <circle cx="11" cy="11" r="6.5" />
      <path d="m16 16 4.5 4.5" />
    </Svg>
  );
}

export function ArrowIcon() {
  return (
    <Svg>
      <path d="M5 12h14" />
      <path d="m13 6 6 6-6 6" />
    </Svg>
  );
}

export function PlusIcon() {
  return (
    <Svg>
      <path d="M12 5v14" />
      <path d="M5 12h14" />
    </Svg>
  );
}

export function UsersIcon() {
  return (
    <Svg>
      <circle cx="9" cy="8.5" r="3.5" />
      <path d="M2.5 20c.6-3.6 3-5.5 6.5-5.5s5.9 1.9 6.5 5.5" />
      <path d="M16 5.2a3.4 3.4 0 0 1 0 6.6" />
      <path d="M18 14.8c2 .6 3.2 2.3 3.6 5.2" />
    </Svg>
  );
}

export function LinkIcon() {
  return (
    <Svg size={16}>
      <path d="M14 4h6v6" />
      <path d="M20 4 10.5 13.5" />
      <path d="M18 14v4.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10" />
    </Svg>
  );
}

export function CheckIcon() {
  return (
    <Svg size={16}>
      <path d="m5 12.5 4.5 4.5L19 7.5" />
    </Svg>
  );
}

export function ShieldIcon() {
  return (
    <Svg size={16}>
      <path d="M12 3 4.5 6v5.5c0 4.4 3 8.2 7.5 9.5 4.5-1.3 7.5-5.1 7.5-9.5V6z" />
    </Svg>
  );
}

export function SparkIcon() {
  return (
    <Svg size={16}>
      <path d="M12 3.5 13.8 9l5.7 1.8-5.7 1.9L12 18.5l-1.8-5.8L4.5 10.8 10.2 9z" />
    </Svg>
  );
}

export function MenuIcon() {
  return (
    <Svg>
      <path d="M4 7h16" />
      <path d="M4 12h16" />
      <path d="M4 17h10" />
    </Svg>
  );
}

export function CloseIcon() {
  return (
    <Svg>
      <path d="m6 6 12 12" />
      <path d="M18 6 6 18" />
    </Svg>
  );
}

export function ThumbIcon({ down }: { down?: boolean }) {
  return (
    <Svg size={16}>
      <g transform={down ? "rotate(180 12 12)" : undefined}>
        <path d="M7 11v8.5H4.5V11z" />
        <path d="M7 11.5 11 4.5c1.6 0 2.5 1 2.2 2.7L12.7 10H18a2 2 0 0 1 2 2.4l-1 5.6a2 2 0 0 1-2 1.5H7" />
      </g>
    </Svg>
  );
}

export function ChevronIcon() {
  return (
    <Svg size={16}>
      <path d="m6 9 6 6 6-6" />
    </Svg>
  );
}

export function BrandMark() {
  return (
    <svg className="brand-svg" width="34" height="34" viewBox="0 0 34 34" aria-hidden="true">
      <rect width="34" height="34" rx="10" fill="#e9b44c" />
      <path d="M9 24V10h7a4.5 4.5 0 0 1 0 9H9" fill="none" stroke="#0f2a24" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="m17 19 6 5" fill="none" stroke="#0f2a24" strokeWidth="2.6" strokeLinecap="round" />
    </svg>
  );
}
