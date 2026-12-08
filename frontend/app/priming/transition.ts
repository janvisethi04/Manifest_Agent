type TransitionView = { step: "hidden" | "quote" | "dissolve" | "timeline"; year: string; reducedMotion: boolean };

const initial: TransitionView = { step: "hidden", year: "", reducedMotion: false };
const years = ["Manifesting 2027 now", "December 2026", "September 2026", "July 2026", "January 2026", "2027"];

class JourneyTransition {
  private view = initial;
  private listeners = new Set<() => void>();
  private animation: AbortController | null = null;

  getSnapshot = () => this.view;
  getServerSnapshot = () => initial;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private publish(view: TransitionView) {
    this.view = view;
    this.listeners.forEach(listener => listener());
  }

  cancel() {
    this.animation?.abort();
    this.animation = null;
    if (this.view !== initial) this.publish(initial);
  }

  async run(reducedMotion: boolean) {
    if (this.animation) return false;
    const animation = new AbortController();
    this.animation = animation;
    const signal = animation.signal;
    const pause = (ms: number) => new Promise<void>((resolve, reject) => {
      function aborted() {
        window.clearTimeout(timer);
        reject(signal.reason);
      }
      const timer = window.setTimeout(() => {
        signal.removeEventListener("abort", aborted);
        resolve();
      }, reducedMotion ? Math.min(ms, 300) : ms);
      signal.addEventListener("abort", aborted, { once: true });
    });
    try {
      this.publish({ step: "quote", year: "", reducedMotion });
      await pause(3000);
      this.publish({ step: "dissolve", year: "", reducedMotion });
      await pause(550);
      for (const [index, year] of years.entries()) {
        this.publish({ step: "timeline", year, reducedMotion });
        await pause(index === 0 ? 1050 : 525);
      }
      return true;
    } catch (error) {
      if (signal.aborted) return false;
      throw error;
    } finally {
      if (this.animation === animation) {
        this.animation = null;
        this.publish(initial);
      }
    }
  }
}

declare global {
  interface Window {
    manifestPrimingTransition?: JourneyTransition;
  }
}

export const journeyTransition = new JourneyTransition();
