import React from "react";

interface SkeletonProps {
  className?: string;
}

export function Skeleton({ className = "" }: SkeletonProps) {
  return <div className={`animate-pulse motion-reduce:animate-none bg-[#E4E8ED] rounded ${className}`} />;
}
