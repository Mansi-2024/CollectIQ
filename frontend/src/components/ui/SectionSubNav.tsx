import { useEffect, useRef } from "react";
import { NavLink, useLocation } from "react-router-dom";
import type { SectionSubNavItem } from "@/components/ui/sectionSubNavConfig";

export function SectionSubNav({
  items,
  ariaLabel,
  activeOverride,
}: {
  items: SectionSubNavItem[];
  ariaLabel: string;
  activeOverride?: string;
}) {
  const navRef = useRef<HTMLElement | null>(null);
  const location = useLocation();

  useEffect(() => {
    const activeEl = navRef.current?.querySelector<HTMLElement>('[aria-current="page"]');
    if (activeEl && typeof activeEl.scrollIntoView === "function") {
      activeEl.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
    }
  }, [location.pathname, location.search, activeOverride]);

  return (
    <nav
      ref={navRef}
      aria-label={ariaLabel}
      className="mb-5 flex gap-1 overflow-x-auto border-b border-[#E2E8F0] pb-px"
    >
      {items.map((item) => {
        const isQueryLink = item.to.includes("?");
        if (isQueryLink || activeOverride !== undefined) {
          const isActive = activeOverride === item.to;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              aria-current={isActive ? "page" : undefined}
              className={`border-b-2 px-3.5 py-2 text-xs font-medium whitespace-nowrap transition-colors focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none ${
                isActive
                  ? "border-[#2563EB] text-[#2563EB]"
                  : "border-transparent text-[#64748B] hover:border-[#CBD5E1] hover:text-[#0F172A]"
              }`}
            >
              {item.label}
            </NavLink>
          );
        }
        return (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) =>
              `border-b-2 px-3.5 py-2 text-xs font-medium whitespace-nowrap transition-colors focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none ${
                isActive
                  ? "border-[#2563EB] text-[#2563EB]"
                  : "border-transparent text-[#64748B] hover:border-[#CBD5E1] hover:text-[#0F172A]"
              }`
            }
          >
            {item.label}
          </NavLink>
        );
      })}
    </nav>
  );
}
