import { flushSync } from "react-dom";

const initial = { index: 0, locked: true, roarVisible: false, roarReady: false };
type View = typeof initial;
type Actions = { back: () => void; next: () => Promise<void>; continueToHero: () => Promise<void> };

class PrimingControls {
  private view: View = initial;
  private listeners = new Set<() => void>();
  private actions: Actions | null = null;

  getSnapshot = () => this.view;
  getServerSnapshot = () => initial;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  bind(actions: Actions) { this.actions = actions; }
  back = () => { this.actions?.back(); };
  next = () => { void this.actions?.next(); };
  continueToHero = () => { void this.actions?.continueToHero(); };

  private update(changes: Partial<View>) {
    const view = { ...this.view, ...changes };
    if (view.index === this.view.index && view.locked === this.view.locked &&
        view.roarVisible === this.view.roarVisible && view.roarReady === this.view.roarReady) return;
    this.view = view;
    this.listeners.forEach(listener => listener());
  }

  showCalendarPage(index: number) {
    // The flip animation measures the newly rendered page immediately.
    flushSync(() => this.update({ index, roarVisible: false }));
  }

  showRoar(roarVisible: boolean) {
    this.update({ roarVisible });
  }

  setAvailability(locked: boolean, roarReady: boolean) {
    this.update({ locked, roarReady });
  }
}

declare global {
  interface Window {
    manifestPrimingControls?: PrimingControls;
  }
}

export const primingControls = new PrimingControls();
