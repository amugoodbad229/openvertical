interface BotAvatarProps {
  color: string;
  size?: number;
  className?: string;
}

/** Small OpenVertical specialist avatar. Quiet enough for a dense workbench. */
export function BotAvatar({ color, size = 28, className = "" }: BotAvatarProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M16 4.2c6.4 0 11 4.2 11 10.4 0 6.2-3.7 11.5-9.2 12.9-1.2.3-2.4.3-3.6 0C8.7 26.1 5 20.8 5 14.6 5 8.4 9.6 4.2 16 4.2Z"
        fill={color}
      />
      <path
        d="M10.2 8.4c1.5-1.3 3.5-2 5.8-2 2.2 0 4.1.6 5.6 1.8-2.8-.6-8.2-.6-11.4.2Z"
        fill="rgba(255,255,255,0.20)"
      />
      <ellipse cx="11.3" cy="18.5" rx="1.5" ry="0.8" fill="rgba(255,255,255,0.11)" />
      <ellipse cx="20.7" cy="18.5" rx="1.5" ry="0.8" fill="rgba(255,255,255,0.11)" />
      <circle cx="12.4" cy="14.9" r="1.65" fill="#171510" />
      <circle cx="19.6" cy="14.9" r="1.65" fill="#171510" />
      <circle cx="12.9" cy="14.3" r="0.52" fill="#fffaf2" />
      <circle cx="20.1" cy="14.3" r="0.52" fill="#fffaf2" />
      <path
        d="M14.3 19.8c1.05.82 2.35.82 3.4 0"
        stroke="#171510"
        strokeWidth="1.25"
        strokeLinecap="round"
        fill="none"
      />
    </svg>
  );
}
