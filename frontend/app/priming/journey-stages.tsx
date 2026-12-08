export function JourneyStages() {
  return (
    <>
      <div id="journeyTransition" className="roar-stage journey-transition" hidden>
        <div id="journeyQuote">
          <blockquote className="journey-quote">“Whatever you can do, or dream you can do, begin it. Boldness has genius, power, magic in it. Begin it now.”</blockquote>
          <p className="quote-credit">Adapted from John Anster’s rendering of Goethe’s <em>Faust</em></p>
        </div>
        <p id="journeyYear" className="journey-year" hidden />
      </div>
      <section id="roarStage" className="roar-stage" aria-labelledby="roarTitle" hidden>
        <div className="roar-figures" aria-hidden="true"><span /><span /></div>
        <div className="roar-content">
          <h2 id="roarTitle" className="roar-title">Roar with courage</h2>
          <p>Say or write your 2027 dream. What are you building, and what does it feel like to live it?</p>
          <div id="roarRecorder" />
          <button id="roarContinueBtn" type="button" className="btn-call" disabled>Continue with Hero</button>
        </div>
      </section>
    </>
  );
}
