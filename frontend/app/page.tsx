import Script from "next/script";
import { journeyMarkup } from "../generated/journey";

export default function JourneyPage() {
  return (
    <>
      <div style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: journeyMarkup }} />
      <Script src="/journey-runtime.js" strategy="afterInteractive" />
    </>
  );
}
