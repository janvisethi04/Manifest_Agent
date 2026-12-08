"use client";

import { useLayoutEffect, useRef, useSyncExternalStore } from "react";
import { journeyTransition } from "./transition";
import { primingControls } from "./controls";

export function JourneyStages() {
  const view = useSyncExternalStore(journeyTransition.subscribe, journeyTransition.getSnapshot, journeyTransition.getServerSnapshot);
  const { roarVisible, roarReady } = useSyncExternalStore(
    primingControls.subscribe, primingControls.getSnapshot, primingControls.getServerSnapshot,
  );
  const year = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => {
    if (view.step !== "timeline" || view.reducedMotion || !year.current?.animate) return;
    const animation = year.current.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 280 });
    return () => animation.cancel();
  }, [view]);
  return (
    <>
      <div id="journeyTransition" className="roar-stage journey-transition" hidden={view.step === "hidden"}>
        <div id="journeyQuote" className={view.step === "dissolve" ? "journey-dissolve" : undefined}
          hidden={view.step === "timeline"}>
          <blockquote className="journey-quote">“Whatever you can do, or dream you can do, begin it. Boldness has genius, power, magic in it. Begin it now.”</blockquote>
          <p className="quote-credit">Adapted from John Anster’s rendering of Goethe’s <em>Faust</em></p>
        </div>
        <p id="journeyYear" className="journey-year" ref={year} hidden={view.step !== "timeline"}>{view.year}</p>
      </div>
      <section id="roarStage" className="roar-stage" aria-labelledby="roarTitle" hidden={!roarVisible}>
        <div className="roar-figures" aria-hidden="true"><span /><span /></div>
        <div className="roar-content">
          <h2 id="roarTitle" className="roar-title">Roar with courage</h2>
          <p>Say or write your 2027 dream. What are you building, and what does it feel like to live it?</p>
          <div id="roarRecorder" />
          <button id="roarContinueBtn" type="button" className="btn-call" disabled={!roarReady}
            onClick={primingControls.continueToHero}>Continue with Hero</button>
        </div>
      </section>
    </>
  );
}
