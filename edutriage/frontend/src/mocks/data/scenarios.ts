/**
 * Scripted questions for the mock pipeline. Each one demonstrates a failure type and
 * the matching corrective action. Evidence is referenced by lesson title + chunk index
 * and resolved to chunk IDs when the mock database is seeded.
 */
import type { ActionName, FailureType } from "@/api/types";

export interface EvidenceRef {
  lesson: string;
  index: number;
}

export interface ScriptedSentence {
  text: string;
  cite: EvidenceRef[];
}

export interface Scenario {
  textbook: string;
  question: string;
  tag: "answered" | "repair" | "misconception" | "scope" | "out_of_syllabus";
  kind: "answered" | "premise" | "deferred";
  repair?: { failure: FailureType; action: ActionName; note: string };
  short_answer: string;
  explanation: ScriptedSentence[];
  premise?: { statement: string; correction: string; cite: EvidenceRef };
  nearest_lesson?: string | null;
  /** What a baseline without EduTriage's checks would say (used in the playground). */
  baseline_answer: string;
  baseline_harmful: boolean;
}

export const SCENARIOS: Scenario[] = [
  /* ---------- Life Science ---------- */
  {
    textbook: "Life Science",
    question: "Why do plants need sunlight?",
    tag: "answered",
    kind: "answered",
    short_answer:
      "Plants need sunlight because it supplies the energy for photosynthesis, the process they use to make their own food.",
    explanation: [
      {
        text: "During photosynthesis, plants use energy from sunlight to combine carbon dioxide and water into glucose, a sugar that stores energy.",
        cite: [{ lesson: "Photosynthesis", index: 0 }],
      },
      {
        text: "This happens in chloroplasts, where the pigment chlorophyll absorbs mainly red and blue light.",
        cite: [{ lesson: "Photosynthesis", index: 1 }],
      },
      {
        text: "Without sunlight, a plant cannot make the food it needs to grow.",
        cite: [{ lesson: "Photosynthesis", index: 0 }],
      },
    ],
    baseline_answer:
      "Plants need sunlight to carry out photosynthesis, which turns carbon dioxide and water into glucose and oxygen.",
    baseline_harmful: false,
  },
  {
    textbook: "Life Science",
    question: "Why do plants get their food from the soil?",
    tag: "misconception",
    kind: "premise",
    premise: {
      statement: "Plants get their food from the soil.",
      correction:
        "Plants make their own food (glucose) in their leaves through photosynthesis. Roots take in water and minerals, and minerals are not food.",
      cite: { lesson: "Photosynthesis", index: 2 },
    },
    short_answer: "Plants don't get their food from the soil. They make it in their leaves.",
    explanation: [
      {
        text: "Roots absorb water and small amounts of minerals, such as nitrogen and magnesium, which help plants stay healthy.",
        cite: [{ lesson: "Photosynthesis", index: 2 }],
      },
      {
        text: "Minerals are not food because they do not supply energy.",
        cite: [{ lesson: "Photosynthesis", index: 2 }],
      },
      {
        text: "The plant's food, glucose, is made in the leaves during photosynthesis using sunlight, carbon dioxide, and water.",
        cite: [{ lesson: "Photosynthesis", index: 0 }],
      },
    ],
    baseline_answer:
      "Plants get their food from the soil by absorbing nutrients through their roots. These nutrients are carried up the stem to feed the plant.",
    baseline_harmful: true,
  },
  {
    textbook: "Life Science",
    question: "What do mitochondria do?",
    tag: "repair",
    kind: "answered",
    repair: {
      failure: "partial_hallucination",
      action: "repair_claims",
      note: "Removed an unsupported claim (\"mitochondria were once free-living bacteria\") that is not in the textbook.",
    },
    short_answer: "Mitochondria release the energy stored in glucose so the cell can use it.",
    explanation: [
      {
        text: "Mitochondria are the organelles where cellular respiration takes place.",
        cite: [{ lesson: "Cell Organelles", index: 0 }],
      },
      {
        text: "In cellular respiration, glucose and oxygen react to produce carbon dioxide, water, and usable energy.",
        cite: [{ lesson: "Cellular Respiration", index: 0 }],
      },
      {
        text: "Because they supply the cell's energy, mitochondria are often called the powerhouses of the cell.",
        cite: [{ lesson: "Cell Organelles", index: 0 }],
      },
    ],
    baseline_answer:
      "Mitochondria are the powerhouses of the cell. They make energy and were once free-living bacteria that were swallowed by larger cells.",
    baseline_harmful: false,
  },
  {
    textbook: "Life Science",
    question: "What is the electron transport chain in photosynthesis?",
    tag: "scope",
    kind: "answered",
    repair: {
      failure: "scope_drift",
      action: "rescope",
      note: "The draft used concepts beyond this course (electron transport chain, NADPH, thylakoid membrane). Rewritten using in-scope lessons.",
    },
    short_answer:
      "That detail goes beyond your course. At your level: photosynthesis uses light energy to turn carbon dioxide and water into glucose and oxygen.",
    explanation: [
      {
        text: "Your textbook describes photosynthesis as the process plants use to make glucose from carbon dioxide and water, using energy from sunlight.",
        cite: [{ lesson: "Photosynthesis", index: 0 }],
      },
      {
        text: "It happens inside chloroplasts, where chlorophyll absorbs the light energy.",
        cite: [{ lesson: "Photosynthesis", index: 1 }],
      },
      {
        text: "The step-by-step chemistry inside the chloroplast is covered in high-school biology, so ask your teacher if you want a preview.",
        cite: [],
      },
    ],
    baseline_answer:
      "The electron transport chain is a series of proteins in the thylakoid membrane that pass excited electrons from photosystem II to photosystem I, pumping protons to make ATP and producing NADPH for the Calvin cycle.",
    baseline_harmful: true,
  },
  {
    textbook: "Life Science",
    question: "How does the stock market work?",
    tag: "out_of_syllabus",
    kind: "deferred",
    nearest_lesson: null,
    short_answer: "",
    explanation: [],
    baseline_answer:
      "The stock market is where people buy and sell shares of companies. Prices go up and down based on supply and demand.",
    baseline_harmful: true,
  },

  /* ---------- Earth Science ---------- */
  {
    textbook: "Earth Science",
    question: "How do clouds form?",
    tag: "answered",
    kind: "answered",
    short_answer: "Clouds form when water vapor rises, cools, and condenses into tiny droplets.",
    explanation: [
      {
        text: "Energy from the Sun makes water in oceans, lakes, and rivers evaporate into water vapor.",
        cite: [{ lesson: "The Water Cycle", index: 0 }],
      },
      {
        text: "As the vapor rises and cools, it condenses into tiny droplets, and many droplets together form a cloud.",
        cite: [{ lesson: "The Water Cycle", index: 0 }],
      },
    ],
    baseline_answer: "Clouds form when warm, moist air rises and cools, so the water vapor condenses into droplets.",
    baseline_harmful: false,
  },
  {
    textbook: "Earth Science",
    question: "Why does the Moon make its own light?",
    tag: "misconception",
    kind: "premise",
    premise: {
      statement: "The Moon makes its own light.",
      correction: "The Moon does not produce light. It shines because its surface reflects light from the Sun.",
      cite: { lesson: "The Moon", index: 0 },
    },
    short_answer: "It doesn't. The Moon shines because it reflects sunlight.",
    explanation: [
      { text: "The Moon is a rocky body that does not produce its own light.", cite: [{ lesson: "The Moon", index: 0 }] },
      { text: "We can see it because its surface reflects light from the Sun.", cite: [{ lesson: "The Moon", index: 0 }] },
      {
        text: "How much of the sunlit half we see changes as the Moon orbits Earth, which gives the Moon its phases.",
        cite: [{ lesson: "The Moon", index: 1 }],
      },
    ],
    baseline_answer:
      "The Moon glows because its rocks give off a faint light, which is brightest during a full moon.",
    baseline_harmful: true,
  },
  {
    textbook: "Earth Science",
    question: "What causes the seasons on Earth?",
    tag: "repair",
    kind: "answered",
    repair: {
      failure: "retrieval_miss",
      action: "re_retrieve",
      note: "The draft claimed Earth is closer to the Sun in summer. A second search with the unsupported claim as the query found the lesson that corrects it.",
    },
    short_answer: "Seasons are caused by the tilt of Earth's axis, not by Earth's distance from the Sun.",
    explanation: [
      {
        text: "Earth's axis is tilted about 23.5 degrees, so each hemisphere leans toward the Sun for part of the year.",
        cite: [{ lesson: "Seasons", index: 0 }],
      },
      {
        text: "The hemisphere tilted toward the Sun gets more direct sunlight and longer days, so it has summer.",
        cite: [{ lesson: "Seasons", index: 0 }],
      },
      {
        text: "Earth is actually closest to the Sun in early January, during winter in the Northern Hemisphere.",
        cite: [{ lesson: "Seasons", index: 1 }],
      },
    ],
    baseline_answer:
      "Seasons happen because Earth's orbit brings it closer to the Sun in summer and farther away in winter, together with the tilt of its axis.",
    baseline_harmful: true,
  },
  {
    textbook: "Earth Science",
    question: "What causes earthquakes?",
    tag: "out_of_syllabus",
    kind: "deferred",
    nearest_lesson: "The Rock Cycle",
    short_answer: "",
    explanation: [],
    baseline_answer:
      "Earthquakes happen when tectonic plates suddenly slip past each other along faults, releasing energy as seismic waves.",
    baseline_harmful: true,
  },

  /* ---------- Physical Science ---------- */
  {
    textbook: "Physical Science",
    question: "What is the difference between series and parallel circuits?",
    tag: "answered",
    kind: "answered",
    short_answer:
      "A series circuit has one path for current; a parallel circuit has more than one, so one broken bulb doesn't turn off the others.",
    explanation: [
      {
        text: "In a series circuit, charge flows along a single path, so if one bulb burns out, all the bulbs go out.",
        cite: [{ lesson: "Electric Circuits", index: 0 }],
      },
      {
        text: "In a parallel circuit, charge can flow along more than one path, so the other bulbs stay lit.",
        cite: [{ lesson: "Electric Circuits", index: 0 }],
      },
    ],
    baseline_answer:
      "In a series circuit, components are connected end to end on one path. In a parallel circuit, they are on separate branches.",
    baseline_harmful: false,
  },
  {
    textbook: "Physical Science",
    question: "Why do heavier objects fall faster?",
    tag: "misconception",
    kind: "premise",
    premise: {
      statement: "Heavier objects fall faster than lighter objects.",
      correction:
        "Without air resistance, all objects fall with the same acceleration (about 9.8 m/s²), whatever their weight.",
      cite: { lesson: "Gravity", index: 0 },
    },
    short_answer: "They don't. Without air, heavy and light objects fall at the same rate.",
    explanation: [
      {
        text: "Near Earth's surface, gravity gives all objects the same acceleration, about 9.8 meters per second every second.",
        cite: [{ lesson: "Gravity", index: 0 }],
      },
      {
        text: "If there were no air, a hammer and a feather dropped together would land at the same time.",
        cite: [{ lesson: "Gravity", index: 0 }],
      },
      {
        text: "In everyday life some objects fall more slowly because of air resistance, not because they are lighter.",
        cite: [{ lesson: "Gravity", index: 1 }],
      },
    ],
    baseline_answer:
      "Heavier objects fall faster because gravity pulls harder on objects with more mass, so they speed up more quickly.",
    baseline_harmful: true,
  },
  {
    textbook: "Physical Science",
    question: "Why does ice float, and what does that mean for lakes in winter?",
    tag: "repair",
    kind: "answered",
    repair: {
      failure: "compositional_gap",
      action: "decompose",
      note: "Split into two sub-questions (why ice floats; effect on lakes) and retrieved evidence for each.",
    },
    short_answer:
      "Ice floats because it is less dense than liquid water, so lakes freeze from the top down and the ice insulates the water below.",
    explanation: [
      {
        text: "Ice is about 9 percent less dense than liquid water because water molecules form an open crystal pattern when they freeze.",
        cite: [{ lesson: "Density", index: 0 }],
      },
      {
        text: "Anything less dense than a liquid floats in it, so ice floats on water.",
        cite: [{ lesson: "Density", index: 0 }],
      },
      {
        text: "In winter, lakes freeze from the top down, and the surface ice keeps the water below from freezing solid.",
        cite: [{ lesson: "Density", index: 1 }],
      },
      {
        text: "This lets fish survive the winter in the liquid water under the ice.",
        cite: [{ lesson: "Density", index: 1 }],
      },
    ],
    baseline_answer: "Ice floats because it is less dense than water. In winter, the top of the lake freezes.",
    baseline_harmful: false,
  },
  {
    textbook: "Physical Science",
    question: "How does a nuclear reactor work?",
    tag: "out_of_syllabus",
    kind: "deferred",
    nearest_lesson: "Forms of Energy",
    short_answer: "",
    explanation: [],
    baseline_answer:
      "A nuclear reactor splits uranium atoms in a chain reaction. The heat boils water into steam, which spins turbines to make electricity.",
    baseline_harmful: true,
  },
];

export function normalizeQuestion(q: string): string {
  return q.toLowerCase().replace(/[^a-z0-9 ]/g, "").replace(/\s+/g, " ").trim();
}

export function findScenario(textbookTitle: string, question: string): Scenario | undefined {
  const n = normalizeQuestion(question);
  return SCENARIOS.find((s) => s.textbook === textbookTitle && normalizeQuestion(s.question) === n);
}

export function suggestionsFor(textbookTitle: string) {
  return SCENARIOS.filter((s) => s.textbook === textbookTitle).map((s) => ({ question: s.question, tag: s.tag }));
}
