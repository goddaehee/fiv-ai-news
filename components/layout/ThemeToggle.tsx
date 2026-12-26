"use client";

import { useEffect, useRef, useState } from "react";
import { Moon, Sun, BookOpen } from "lucide-react";
import { useTheme } from "./SiteShell";
import { THEME_LABEL, THEMES, type ThemeName } from "@/lib/theme";

const ICO: Record<ThemeName, typeof Moon> = {
  light: Moon,
  dark: Sun,
  sepia: BookOpen,
};

export function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const Icon = ICO[theme];

  useEffect(() => {
    if (!open) return;
    menu.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus();
    const onDoc = (e: Event) => {
      if (!wrap.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onDoc);
    document.addEventListener("focusin", onDoc);
    return () => {
      document.removeEventListener("pointerdown", onDoc);
      document.removeEventListener("focusin", onDoc);
    };
  }, [open]);

  return (
    <div className="theme-wrap" ref={wrap}>
      <button
        type="button"
        ref={trigger}
        onKeyDown={(e) => {
          if (e.key === "Escape" && open) {
            e.preventDefault();
            e.stopPropagation();
            setOpen(false);
          } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            if (open) menu.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus();
            else setOpen(true);
          }
        }}
        className="theme-toggle"
        aria-label={`테마: ${THEME_LABEL[theme]}. 바꾸려면 누르세요`}
        aria-haspopup="menu"
        aria-expanded={open}
        title={`테마: ${THEME_LABEL[theme]}`}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon size={21} strokeWidth={2} />
      </button>
      {open ? (
        <div ref={menu} className="theme-menu" role="menu" aria-label="테마 선택"
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.preventDefault();
              e.stopPropagation();
              trigger.current?.focus();
              setOpen(false);
              return;
            }
            if (e.key === "Tab") {
              // Resume native tab order from the trigger, in either direction.
              trigger.current?.focus();
              setOpen(false);
              return;
            }
            const items = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]'));
            const i = items.indexOf(document.activeElement as HTMLButtonElement);
            const next = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 :
              e.key === "ArrowDown" ? (i + 1) % items.length :
              e.key === "ArrowUp" ? (i + items.length - 1) % items.length : -1;
            if (next >= 0) {
              e.preventDefault();
              items[next]?.focus();
            }
          }}>
          {THEMES.map((t) => (
            <button
              tabIndex={-1}
              key={t}
              type="button"
              role="menuitemradio"
              aria-checked={theme === t}
              className={theme === t ? "on" : undefined}
              onClick={() => {
                trigger.current?.focus();
                setTheme(t);
                setOpen(false);
              }}
            >
              {THEME_LABEL[t]}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
