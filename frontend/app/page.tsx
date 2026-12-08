import { journeyMarkup } from "../generated/journey";
import { JourneyClient } from "./journey-client";

export default function JourneyPage() {
  return <JourneyClient markup={journeyMarkup} />;
}
