"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ComponentProps } from "react";

/**
 * A link that prefetches only when someone shows intent (pointer over it, keyboard focus, a touch), never on sight.
 *
 * The layout's AutoRefresh calls router.refresh() every minute, and a refresh clears the prefetch cache, so every
 * plain <Link> on screen prefetched again: the header's ~17 links cost each open tab ~17 server renders a minute
 * (audit 2026-12-01, F4). Intent prefetch keeps the click fast without the background load.
 */
export function HoverLink({ href, onPointerEnter, onFocus, onTouchStart, ...rest }: ComponentProps<typeof Link> & { href: string }) {
  const router = useRouter();
  const warm = () => router.prefetch(href);
  return (
    <Link
      href={href}
      prefetch={false}
      onPointerEnter={(e) => (warm(), onPointerEnter?.(e))}
      onFocus={(e) => (warm(), onFocus?.(e))}
      onTouchStart={(e) => (warm(), onTouchStart?.(e))}
      {...rest}
    />
  );
}
