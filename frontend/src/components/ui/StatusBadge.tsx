import React from "react";

export type BadgeVariant = "success" | "warning" | "danger" | "info" | "neutral" | "purple";

interface StatusBadgeProps {
  variant?: BadgeVariant;
  dot?: boolean;
  children: React.ReactNode;
  className?: string;
  title?: string;
}

const VARIANT_CLASSES: Record<BadgeVariant, { pill: string; dot: string }> = {
  success: {
    pill: "bg-[#E1F0EC] text-[#0D6A5B] ring-[#0D6A5B]/20",
    dot: "bg-[#0D6A5B]",
  },
  warning: {
    pill: "bg-[#F9EED9] text-[#8A5300] ring-[#2C5584]/30",
    dot: "bg-[#2C5584]",
  },
  danger: {
    pill: "bg-[#FBE7E4] text-[#AD2417] ring-[#AD2417]/20",
    dot: "bg-[#AD2417]",
  },
  info: {
    pill: "bg-[#E4ECF6] text-[#142030] ring-[#142030]/18",
    dot: "bg-[#142030]",
  },
  neutral: {
    pill: "bg-[#E4E8ED] text-[#142030]/75 ring-[#142030]/12",
    dot: "bg-[#142030]/45",
  },
  purple: {
    pill: "bg-[#E4ECF6] text-[#5C3D6E] ring-[#5C3D6E]/20",
    dot: "bg-[#5C3D6E]",
  },
};

export function StatusBadge({
  variant = "neutral",
  dot = false,
  children,
  className = "",
  title,
}: StatusBadgeProps) {
  const styles = VARIANT_CLASSES[variant] || VARIANT_CLASSES.neutral;
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap shrink-0 rounded-full px-2.5 py-0.5 text-[11.5px] font-medium ring-1 ring-inset ${styles.pill} ${className}`}
    >
      {dot && <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${styles.dot}`} />}
      {children}
    </span>
  );
}
