// Brand & Copy Constants — Warm, Human Editorial Voice

export const APP_NAME = "The Anticipatory Shop";
export const APP_TAGLINE = "An agent that listens, understands, and locks in early.";

export interface SampleRequest {
  id: string;
  chipLabel: string;
  tag: "hinglish" | "correction" | "late_constraint" | "plain";
  text: string;
  targetId: string;
  description: string;
}

export const SAMPLE_REQUESTS: SampleRequest[] = [
  {
    id: "sample-hinglish",
    chipLabel: "Try: Hinglish",
    tag: "hinglish",
    text: "mujhe Loomsy green casual shoes size eight chahiye please",
    targetId: "P0109",
    description: "Code-mixed Hindi with number word and politeness cue",
  },
  {
    id: "sample-correction",
    chipLabel: "Try: correction",
    tag: "correction",
    text: "show me black no wait white sneakers size 9 under 3000 if you have it",
    targetId: "P0083",
    description: "Mid-stream reversal: black → white, holds cooldown, then locks early",
  },
  {
    id: "sample-late-constraint",
    chipLabel: "Try: late constraint",
    tag: "late_constraint",
    text: "show me Sonquil headphones under 7500, also, in blue for my brother",
    targetId: "P0982",
    description: "Narrows candidates under ₹7,500, then commits early after blue arrives",
  },
  {
    id: "sample-plain",
    chipLabel: "Try: plain accumulation",
    tag: "plain",
    text: "hi, I want Loomsy navy blue casual sneakers within forty five hundred, size 7 if you have it",
    targetId: "P0086",
    description: "Spelled out numbers and multi-step narrowing before early commit",
  },
];
