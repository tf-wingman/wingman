import { useEffect, useId, useRef, type ReactNode } from "react";

export function Menu({
  label,
  icon,
  items,
}: {
  label: string;
  icon: ReactNode;
  items: { label: string; run: () => void }[];
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  function place() {
    const anchor = trigger.current?.getBoundingClientRect();
    const menu = popup.current;
    if (!anchor || !menu?.matches(":popover-open")) return;
    const { innerWidth, innerHeight } = window;
    const width = menu.offsetWidth;
    const height = menu.offsetHeight;
    const left = Math.max(
      8,
      anchor.left + width <= innerWidth - 8
        ? anchor.left
        : anchor.right - width,
    );
    const below = anchor.bottom + 4;
    const top =
      below + height < innerHeight - 8
        ? below
        : Math.max(8, anchor.top - height - 4);
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
  }
  useEffect(() => {
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, []);
  return (
    <>
      <button
        type="button"
        ref={trigger}
        className="coding-icon-button"
        aria-label={label}
        title={label}
        popoverTarget={id}
      >
        {icon}
      </button>
      <div
        className="coding-menu"
        popover="auto"
        id={id}
        ref={popup}
        onToggle={(event) => {
          if (event.newState === "open") {
            place();
            event.currentTarget
              .querySelector("button")
              ?.focus({ preventScroll: true });
          } else if (document.activeElement === document.body) {
            trigger.current?.focus({ preventScroll: true });
          }
        }}
        aria-label={label}
        onKeyDown={(event) => {
          if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key))
            return;
          const actions = Array.from(
            event.currentTarget.querySelectorAll("button"),
          );
          const current = actions.indexOf(event.target as HTMLButtonElement);
          const index =
            event.key === "Home"
              ? 0
              : event.key === "End"
                ? actions.length - 1
                : (current +
                    (event.key === "ArrowDown" ? 1 : -1) +
                    actions.length) %
                  actions.length;
          event.preventDefault();
          actions[index]?.focus();
        }}
      >
        {items.map(({ label: title, run }) => (
          <button
            type="button"
            key={title}
            onClick={() => {
              popup.current?.hidePopover();
              run();
            }}
          >
            {title}
          </button>
        ))}
      </div>
    </>
  );
}
