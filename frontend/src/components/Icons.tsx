import React from "react";

type IconProps = { size?: number; className?: string; strokeWidth?: number };

function base(
  children: React.ReactNode,
  { size = 22, className, strokeWidth = 1.7 }: IconProps
) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

export const IconHome = (p: IconProps) =>
  base(
    <>
      <path d="M3.5 10.6 12 3.8l8.5 6.8V20a1 1 0 0 1-1 1h-5v-6h-5v6h-5a1 1 0 0 1-1-1z" />
    </>,
    p
  );

export const IconHeart = (p: IconProps) =>
  base(<path d="M12 20.2s-7.6-4.6-7.6-9.6A4.4 4.4 0 0 1 12 7.7a4.4 4.4 0 0 1 7.6 2.9c0 5-7.6 9.6-7.6 9.6Z" />, p);

export const IconMoon = (p: IconProps) =>
  base(<path d="M20 14.2A8.2 8.2 0 0 1 9.8 4 8.2 8.2 0 1 0 20 14.2Z" />, p);

export const IconDrop = (p: IconProps) =>
  base(<path d="M12 3.4c3 3.7 5.6 6.7 5.6 9.6a5.6 5.6 0 1 1-11.2 0c0-2.9 2.6-5.9 5.6-9.6Z" />, p);

export const IconBrain = (p: IconProps) =>
  base(
    <>
      <path d="M9.5 4.2A3 3 0 0 0 6.6 7a2.8 2.8 0 0 0-1.4 5.1A3 3 0 0 0 6.4 17a3 3 0 0 0 3 3.2V4.2Z" />
      <path d="M14.5 4.2A3 3 0 0 1 17.4 7a2.8 2.8 0 0 1 1.4 5.1A3 3 0 0 1 17.6 17a3 3 0 0 1-3 3.2V4.2Z" />
      <path d="M9.5 9.2h2M12.5 13h2" />
    </>,
    p
  );

export const IconRun = (p: IconProps) =>
  base(
    <>
      <circle cx="15.2" cy="4.6" r="1.8" />
      <path d="M13.4 8.2 10 11l1.6 3.2-2.2 5M13.4 8.2l3 2 2.4.6M11.6 14.2l3.4 1.4 1 3.6" />
    </>,
    p
  );

export const IconScale = (p: IconProps) =>
  base(
    <>
      <rect x="4" y="4" width="16" height="16" rx="4" />
      <path d="M8.2 10.4a4.6 4.6 0 0 1 7.6 0" />
      <path d="M12 10.4v2.2" />
    </>,
    p
  );

export const IconCalendar = (p: IconProps) =>
  base(
    <>
      <rect x="3.6" y="5" width="16.8" height="15.4" rx="3" />
      <path d="M8 3.4v3.2M16 3.4v3.2M3.6 10h16.8" />
    </>,
    p
  );

export const IconSync = (p: IconProps) =>
  base(
    <>
      <path d="M20 11.4A8 8 0 0 0 6.3 6.6L4 9" />
      <path d="M4 5.2V9h3.8" />
      <path d="M4 12.6a8 8 0 0 0 13.7 4.8L20 15" />
      <path d="M20 18.8V15h-3.8" />
    </>,
    p
  );

export const IconSettings = (p: IconProps) =>
  base(
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 14.2a1.6 1.6 0 0 0 .3 1.8l.1.1a1.9 1.9 0 1 1-2.7 2.7l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V20a1.9 1.9 0 1 1-3.8 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a1.9 1.9 0 1 1-2.7-2.7l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H4a1.9 1.9 0 1 1 0-3.8h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a1.9 1.9 0 1 1 2.7-2.7l.1.1a1.6 1.6 0 0 0 1.8.3H10a1.6 1.6 0 0 0 1-1.5V4a1.9 1.9 0 1 1 3.8 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a1.9 1.9 0 1 1 2.7 2.7l-.1.1a1.6 1.6 0 0 0-.3 1.8V10a1.6 1.6 0 0 0 1.5 1H20a1.9 1.9 0 1 1 0 3.8h-.1a1.6 1.6 0 0 0-1.5 1Z" />
    </>,
    p
  );

export const IconGrid = (p: IconProps) =>
  base(
    <>
      <rect x="3.8" y="3.8" width="7" height="7" rx="2" />
      <rect x="13.2" y="3.8" width="7" height="7" rx="2" />
      <rect x="3.8" y="13.2" width="7" height="7" rx="2" />
      <rect x="13.2" y="13.2" width="7" height="7" rx="2" />
    </>,
    p
  );

export const IconChevron = (p: IconProps) => base(<path d="m9.5 5.5 7 6.5-7 6.5" />, p);

export const IconRefresh = (p: IconProps) =>
  base(<path d="M20 12a8 8 0 1 1-2.6-5.9M20 4.4V10h-5.6" />, p);

export const IconAlert = (p: IconProps) =>
  base(
    <>
      <path d="M12 4.2 21 19.4H3z" />
      <path d="M12 9.4v4.4M12 16.6h.01" />
    </>,
    p
  );


export const IconClose = (p: IconProps) => base(<path d="M6 6l12 12M18 6 6 18" />, p);

export const IconKey = (p: IconProps) =>
  base(
    <>
      <circle cx="8" cy="15.5" r="3.5" />
      <path d="m10.6 13 8-8M17 5.4l1.8 1.8M15 7.4l1.8 1.8" />
    </>,
    p
  );

export const IconCopy = (p: IconProps) =>
  base(
    <>
      <rect x="8.4" y="8.4" width="11.4" height="11.4" rx="2.4" />
      <path d="M15.6 8.4V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7.6a2 2 0 0 0 2 2h2.4" />
    </>,
    p
  );

export const IconQr = (p: IconProps) =>
  base(
    <>
      <rect x="3.6" y="3.6" width="6.2" height="6.2" rx="1.4" />
      <rect x="14.2" y="3.6" width="6.2" height="6.2" rx="1.4" />
      <rect x="3.6" y="14.2" width="6.2" height="6.2" rx="1.4" />
      <path d="M14.2 14.2h2.6v2.6h-2.6zM18.2 18.2h2.2v2.2h-2.2z" />
    </>,
    p
  );

export const IconSun = (p: IconProps) =>
  base(
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.8v2M12 19.2v2M2.8 12h2M19.2 12h2M5.5 5.5l1.4 1.4M17.1 17.1l1.4 1.4M18.5 5.5l-1.4 1.4M6.9 17.1l-1.4 1.4" />
    </>,
    p
  );

export const IconInfo = (p: IconProps) =>
  base(
    <>
      <circle cx="12" cy="12" r="8.6" />
      <path d="M12 11v5.2M12 7.8h.01" />
    </>,
    p
  );

export const IconPlus = (p: IconProps) => base(<path d="M12 5v14M5 12h14" />, p);

export const IconTrash = (p: IconProps) =>
  base(
    <>
      <path d="M4.6 6.8h14.8M9.4 6.8V5a1.4 1.4 0 0 1 1.4-1.4h2.4A1.4 1.4 0 0 1 14.6 5v1.8" />
      <path d="M6.6 6.8 7.5 19a1.6 1.6 0 0 0 1.6 1.5h5.8a1.6 1.6 0 0 0 1.6-1.5l.9-12.2" />
    </>,
    p
  );



export const IconBike = (p: IconProps) =>
  base(
    <>
      <circle cx="5.6" cy="17" r="3.3" />
      <circle cx="18.4" cy="17" r="3.3" />
      <path d="M5.6 17l4.1-6.2h4.6L18.4 17" />
      <path d="M9.3 10.8 8 8.4h2.4M15.2 10.8l1.9-3.6h1.9M12.6 17h-2.2" />
    </>,
    p
  );

export const IconWalk = (p: IconProps) =>
  base(
    <>
      <circle cx="13.4" cy="4.6" r="1.7" />
      <path d="M13.2 7.6 11 12l2 2.6-.9 5.8M11 12l-2.6 1.2L6.6 17M13 14.6l2.5 2.1 1 3.6" />
    </>,
    p
  );

export const IconSwim = (p: IconProps) =>
  base(
    <>
      <circle cx="16.6" cy="7.2" r="1.7" />
      <path d="M4 12.4l3.6-2.6 3.2 1.6 3-1.2" />
      <path d="M3.4 17.4c1.4-1.2 2.9-1.2 4.3 0 1.4 1.2 2.9 1.2 4.3 0 1.4-1.2 2.9-1.2 4.3 0 1.4 1.2 2.9 1.2 4.3 0" />
    </>,
    p
  );

export const IconDumbbell = (p: IconProps) =>
  base(
    <>
      <path d="M6.4 9.2v5.6M4.2 10.4v3.2M17.6 9.2v5.6M19.8 10.4v3.2M6.4 12h11.2" />
    </>,
    p
  );

export const IconCheck = (p: IconProps) => base(<path d="m5 12.6 4.4 4.4L19 7.6" />, p);
