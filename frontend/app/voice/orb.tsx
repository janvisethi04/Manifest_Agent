"use client";

import type { CSSProperties } from "react";

const bars = [14, 20, 53, 33, 60, 34, 10];

class OrbMotion {
  private stage: HTMLDivElement | null = null;

  attach = (stage: HTMLDivElement | null) => { this.stage = stage; };

  render(speaking: boolean, value: number) {
    const stage = this.stage;
    if (!stage) return;
    const level = Number.isFinite(value) ? Math.max(0, value) : 0;
    stage.classList.toggle("assistant-speaking", speaking);
    stage.style.setProperty("--orb-scale", (1 + Math.min(level * 0.28, 0.2)).toFixed(3));
    stage.style.setProperty("--inner-scale", (1 + Math.min(level * 0.35, 0.26)).toFixed(3));
    stage.style.setProperty("--outer-scale", (1 + Math.min(level * 0.45, 0.32)).toFixed(3));
    stage.style.setProperty("--glow-scale", (1 + Math.min(level * 0.5, 0.36)).toFixed(3));
    stage.style.setProperty("--bright-boost", `${Math.round(Math.min(level * 48, 22))}px`);
    stage.style.setProperty("--dim-boost", `${Math.round(Math.min(level * 48, 22) * 0.75)}px`);
  }
}

export const orbMotion = new OrbMotion();

export function HeroOrb() {
  return (
    <div className="orb-stage react-orb-stage" aria-hidden="true" ref={orbMotion.attach}>
      <div id="orbGlow" className="orb-glow" />
      <div id="orbRingOuter" className="orb-ring-outer" />
      <div id="orbRingInner" className="orb-ring-inner" />
      <div className="orb-constellation" aria-hidden="true">
        <span>✦</span><span>✧</span><span>☽</span>
      </div>
      <div id="orb" className="orb">
        <div id="wave" className="wave">
          {bars.map(height => <span key={height} style={{ "--bar-height": `${height}px` } as CSSProperties} />)}
        </div>
      </div>
    </div>
  );
}
