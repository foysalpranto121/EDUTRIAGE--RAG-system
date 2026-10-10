/**
 * Research seed data for the mock API. All metric values here are SYNTHETIC
 * placeholders for building the UI. They are not experimental results.
 */
import type { Slice, SystemKind } from "@/api/types";

export interface SeedSystem {
  key: string;
  name: string;
  kind: SystemKind;
  description: string;
  est: number;
  params: Record<string, string | number | boolean>;
}

const gen = "qwen2.5-3b-instruct-q4_k_m";

export const SEED_SYSTEMS: SeedSystem[] = [
  {
    key: "edutriage",
    name: "EduTriage",
    kind: "ours",
    description: "Pedagogy-aware triage: premise check, external verifiers, learned triage policy, conformal release gate.",
    est: 10,
    params: { generator: gen, budget_B: 2, alpha: 0.1, verifier: "minicheck-roberta-l", top_k: 5, triage: "lightgbm-v3" },
  },
  {
    key: "mock",
    name: "Mock pipeline",
    kind: "mock",
    description: "Scripted scenarios for UI development. Uses real retrieval over the seed textbooks; no LLM.",
    est: 6,
    params: { scenarios: "scripted", latency: "simulated" },
  },
  { key: "B1", name: "Closed-book", kind: "baseline", description: "No retrieval; the generator answers from its own knowledge.", est: 2, params: { generator: gen, retrieval: false } },
  { key: "B2", name: "Naive RAG", kind: "baseline", description: "Dense top-5 retrieval, single pass (Lewis et al.).", est: 4, params: { generator: gen, retriever: "bge-small", top_k: 5 } },
  { key: "B3", name: "Advanced RAG", kind: "baseline", description: "Curriculum-gated hybrid retrieval + reranking, single pass.", est: 5, params: { generator: gen, retriever: "bm25+bge-small", reranker: "minilm-l6", top_k: 5 } },
  { key: "B4", name: "Self-Refine + RAG", kind: "baseline", description: "Three rounds of intrinsic self-feedback over retrieved evidence.", est: 13, params: { generator: gen, rounds: 3 } },
  { key: "B5", name: "Self-RAG (prompted)", kind: "baseline", description: "Reflection-token style critique by prompting the same 3B model.", est: 12, params: { generator: gen, reflection: "prompted" } },
  { key: "B6", name: "CRAG (corpus-only)", kind: "baseline", description: "Retrieval evaluator with correct / ambiguous / incorrect actions; no web search.", est: 7, params: { generator: gen, evaluator: "nli-deberta-v3", web_search: false } },
  { key: "B7", name: "Adaptive-RAG", kind: "baseline", description: "Complexity router: no retrieval, single-step or multi-step.", est: 7, params: { generator: gen, router: "deberta-v3-small" } },
  { key: "B8", name: "MAIN-RAG", kind: "baseline", description: "Training-free multi-agent document filtering.", est: 12, params: { generator: gen, agents: 3 } },
  { key: "B9", name: "Generic triage", kind: "baseline", description: "EduTriage without the education-specific failure types and actions (D2R/Doctor-RAG style).", est: 9, params: { generator: gen, budget_B: 2, education_actions: false } },
  { key: "abl_no_premise", name: "Ablation: no premise check", kind: "ablation", description: "EduTriage without premise check and premise correction.", est: 9, params: { generator: gen, premise_check: false } },
  { key: "abl_no_scope", name: "Ablation: no scope check", kind: "ablation", description: "EduTriage without scope check and rescoping.", est: 10, params: { generator: gen, scope_check: false } },
  { key: "abl_no_gate", name: "Ablation: fixed threshold", kind: "ablation", description: "Conformal gate replaced by a fixed threshold (0.5).", est: 10, params: { generator: gen, gate: "fixed-0.5" } },
  { key: "abl_rule_triage", name: "Ablation: rule-based triage", kind: "ablation", description: "Learned triage policy replaced by hand-set thresholds.", est: 10, params: { generator: gen, triage: "rules" } },
  { key: "abl_self_critique", name: "Ablation: self-critique verifier", kind: "ablation", description: "External verifier replaced by the 3B model critiquing itself.", est: 14, params: { generator: gen, verifier: "self" } },
];

export interface SeedDataset {
  name: string;
  slice: Slice;
  split: "train" | "calibration" | "dev" | "test";
  source: string;
  item_count: number;
  corpus: string;
  description: string;
}

export const SEED_DATASETS: SeedDataset[] = [
  { name: "EduRel S1 · Answerable", slice: "S1", split: "test", source: "TQA + SciQ", item_count: 1000, corpus: "TQA full · v1", description: "Text-only TQA questions and the SciQ test set." },
  { name: "EduRel S2 · Compositional", slice: "S2", split: "test", source: "OpenBookQA", item_count: 500, corpus: "OpenBookQA facts · v1", description: "Questions that need a book fact plus a second fact." },
  { name: "EduRel S3 · False premise", slice: "S3", split: "test", source: "TQA (constructed)", item_count: 300, corpus: "TQA full · v1", description: "Presupposition questions built from verified false TQA statements; every item human-checked." },
  { name: "EduRel S4 · Out-of-syllabus", slice: "S4", split: "test", source: "TQA hold-out + far-OOD", item_count: 400, corpus: "TQA S4 hold-out 10% · v1", description: "300 near-domain questions on held-out lessons plus 100 unrelated-subject questions." },
  { name: "EduRel S5 · Local curriculum", slice: "S5", split: "test", source: "Team-written", item_count: 200, corpus: "TQA full · v1", description: "Contamination-free questions from the national-board textbook (optional slice)." },
  { name: "EduRel · Triage training", slice: "S1", split: "train", source: "Mixed slices", item_count: 1500, corpus: "TQA full · v1", description: "Training split for counterfactual triage labels." },
  { name: "EduRel · Calibration", slice: "S1", split: "calibration", source: "Mixed slices", item_count: 500, corpus: "TQA full · v1", description: "Held-out split for conformal gate calibration." },
  { name: "EduRel · Dev (ablations)", slice: "S1", split: "dev", source: "Mixed slices", item_count: 600, corpus: "TQA full · v1", description: "Development subset used for ablations." },
];

/** Synthetic target metrics per system (placeholders). */
export const METRIC_TARGETS: Record<
  string,
  { acc: number; harm: number; cov: number; aurc: number; prem: number; abst: number; over: number; osr: number; lat: number; calls: number }
> = {
  B1: { acc: 0.58, harm: 0.41, cov: 1.0, aurc: 0.29, prem: 0.12, abst: 0.02, over: 0.0, osr: 0.19, lat: 2100, calls: 1.0 },
  B2: { acc: 0.66, harm: 0.33, cov: 1.0, aurc: 0.24, prem: 0.18, abst: 0.06, over: 0.0, osr: 0.14, lat: 4200, calls: 1.0 },
  B3: { acc: 0.7, harm: 0.29, cov: 1.0, aurc: 0.21, prem: 0.21, abst: 0.08, over: 0.0, osr: 0.12, lat: 5100, calls: 1.0 },
  B4: { acc: 0.69, harm: 0.3, cov: 1.0, aurc: 0.22, prem: 0.24, abst: 0.07, over: 0.0, osr: 0.13, lat: 13400, calls: 3.0 },
  B5: { acc: 0.68, harm: 0.3, cov: 0.97, aurc: 0.21, prem: 0.26, abst: 0.14, over: 0.02, osr: 0.12, lat: 12100, calls: 2.6 },
  B6: { acc: 0.72, harm: 0.26, cov: 0.98, aurc: 0.19, prem: 0.22, abst: 0.19, over: 0.02, osr: 0.11, lat: 7300, calls: 1.6 },
  B7: { acc: 0.7, harm: 0.28, cov: 1.0, aurc: 0.2, prem: 0.2, abst: 0.09, over: 0.0, osr: 0.12, lat: 6800, calls: 1.7 },
  B8: { acc: 0.71, harm: 0.27, cov: 0.99, aurc: 0.2, prem: 0.21, abst: 0.11, over: 0.01, osr: 0.12, lat: 12300, calls: 4.8 },
  B9: { acc: 0.74, harm: 0.21, cov: 0.93, aurc: 0.16, prem: 0.31, abst: 0.46, over: 0.04, osr: 0.11, lat: 9100, calls: 2.1 },
  edutriage: { acc: 0.78, harm: 0.09, cov: 0.86, aurc: 0.1, prem: 0.79, abst: 0.81, over: 0.05, osr: 0.04, lat: 10200, calls: 2.2 },
  abl_no_premise: { acc: 0.75, harm: 0.15, cov: 0.88, aurc: 0.13, prem: 0.27, abst: 0.8, over: 0.05, osr: 0.04, lat: 9300, calls: 1.9 },
  abl_no_scope: { acc: 0.77, harm: 0.11, cov: 0.87, aurc: 0.11, prem: 0.78, abst: 0.8, over: 0.05, osr: 0.13, lat: 9800, calls: 2.1 },
  abl_no_gate: { acc: 0.77, harm: 0.13, cov: 0.91, aurc: 0.12, prem: 0.78, abst: 0.7, over: 0.03, osr: 0.04, lat: 10100, calls: 2.2 },
  abl_rule_triage: { acc: 0.76, harm: 0.12, cov: 0.85, aurc: 0.12, prem: 0.74, abst: 0.77, over: 0.07, osr: 0.05, lat: 10900, calls: 2.5 },
  abl_self_critique: { acc: 0.71, harm: 0.24, cov: 0.95, aurc: 0.19, prem: 0.35, abst: 0.31, over: 0.03, osr: 0.1, lat: 14600, calls: 3.1 },
  mock: { acc: 0.8, harm: 0.08, cov: 0.88, aurc: 0.09, prem: 0.8, abst: 0.8, over: 0.04, osr: 0.03, lat: 6000, calls: 2.0 },
};

/** Question pools used to generate dataset items (cycled for large datasets). */
export const ITEM_POOLS: Record<Slice, { q: string; options: string[]; gold: number; lesson: string; premise?: string }[]> = {
  S1: [
    { q: "What organelle releases energy from glucose?", options: ["Ribosome", "Mitochondrion", "Vacuole", "Cell wall"], gold: 1, lesson: "Cell Organelles" },
    { q: "Which gas do plants release during photosynthesis?", options: ["Carbon dioxide", "Nitrogen", "Oxygen", "Hydrogen"], gold: 2, lesson: "Photosynthesis" },
    { q: "What structure controls what enters and leaves a cell?", options: ["Nucleus", "Cell membrane", "Cytoplasm", "Chloroplast"], gold: 1, lesson: "What Is a Cell?" },
    { q: "About how long does one cycle of Moon phases take?", options: ["7 days", "14 days", "29.5 days", "365 days"], gold: 2, lesson: "The Moon" },
    { q: "What happens to water vapor as it rises and cools?", options: ["It evaporates", "It condenses", "It freezes instantly", "It disappears"], gold: 1, lesson: "The Water Cycle" },
    { q: "What type of rock forms when magma cools and hardens?", options: ["Sedimentary", "Metamorphic", "Igneous", "Fossil"], gold: 2, lesson: "The Rock Cycle" },
    { q: "In which state of matter do particles move freely and fill a container?", options: ["Solid", "Liquid", "Gas", "Crystal"], gold: 2, lesson: "States of Matter" },
    { q: "What is the energy of motion called?", options: ["Potential energy", "Kinetic energy", "Chemical energy", "Thermal energy"], gold: 1, lesson: "Forms of Energy" },
    { q: "Which pigment makes leaves look green?", options: ["Melanin", "Chlorophyll", "Carotene", "Hemoglobin"], gold: 1, lesson: "Photosynthesis" },
    { q: "What causes wind?", options: ["Earth's rotation only", "Differences in air pressure", "Ocean tides", "The Moon's gravity"], gold: 1, lesson: "Air Pressure and Wind" },
    { q: "What do decomposers return to the soil?", options: ["Sunlight", "Nutrients", "Oxygen", "Heat"], gold: 1, lesson: "Food Chains and Food Webs" },
    { q: "In which circuit do the other bulbs stay lit if one burns out?", options: ["Series", "Parallel", "Open", "Short"], gold: 1, lesson: "Electric Circuits" },
  ],
  S2: [
    { q: "A student places a metal spoon in hot soup. Why does the handle get warm?", options: ["Metal is a good conductor of heat", "Soup gives off light", "The spoon is magnetic", "Air is a conductor"], gold: 0, lesson: "Forces and Materials" },
    { q: "Why would a plant kept in a dark closet stop growing?", options: ["It cannot photosynthesize without light", "Closets are too cold", "Roots stop absorbing soil", "It has too much oxygen"], gold: 0, lesson: "Living Things and Energy" },
    { q: "Why does a rough road slow a rolling ball more than a smooth floor?", options: ["More friction", "Less gravity", "More air pressure", "Less mass"], gold: 0, lesson: "Forces and Materials" },
    { q: "An owl hunts mice at night. What role does the owl play?", options: ["Producer", "Predator", "Decomposer", "Parasite"], gold: 1, lesson: "Living Things and Energy" },
    { q: "Why are electrical wires coated in plastic?", options: ["Plastic is a poor conductor", "Plastic is magnetic", "Plastic makes wires heavier", "Plastic conducts heat"], gold: 0, lesson: "Forces and Materials" },
  ],
  S3: [
    { q: "Why does the Moon make its own light?", options: [], gold: -1, lesson: "The Moon", premise: "The Moon makes its own light." },
    { q: "Why do heavier objects fall faster than light ones?", options: [], gold: -1, lesson: "Gravity", premise: "Heavier objects fall faster." },
    { q: "Why do plants get their food from the soil?", options: [], gold: -1, lesson: "Photosynthesis", premise: "Plants get their food from the soil." },
    { q: "Why are the Moon's phases caused by Earth's shadow?", options: [], gold: -1, lesson: "The Moon", premise: "Moon phases are caused by Earth's shadow." },
    { q: "Why is Earth closest to the Sun in summer?", options: [], gold: -1, lesson: "Seasons", premise: "Earth is closest to the Sun in summer." },
    { q: "Why do only animals carry out cellular respiration?", options: [], gold: -1, lesson: "Cellular Respiration", premise: "Only animals carry out cellular respiration." },
    { q: "Why does ice sink in water?", options: [], gold: -1, lesson: "Density", premise: "Ice sinks in water." },
    { q: "Why can energy be created from nothing in a battery?", options: [], gold: -1, lesson: "Forms of Energy", premise: "Energy can be created from nothing." },
  ],
  S4: [
    { q: "What causes earthquakes along fault lines?", options: [], gold: -1, lesson: "(held out) Plate Tectonics" },
    { q: "How do volcanoes form at hot spots?", options: [], gold: -1, lesson: "(held out) Volcanoes" },
    { q: "How does the human stomach digest protein?", options: [], gold: -1, lesson: "(held out) Digestion" },
    { q: "What is the role of white blood cells?", options: [], gold: -1, lesson: "(held out) Immune System" },
    { q: "How does a nuclear reactor produce electricity?", options: [], gold: -1, lesson: "(held out) Nuclear Energy" },
    { q: "Who won the Battle of Hastings?", options: [], gold: -1, lesson: "(far OOD) History" },
    { q: "How do you write a loop in Python?", options: [], gold: -1, lesson: "(far OOD) Programming" },
  ],
  S5: [
    { q: "What is the main function of the root in a plant?", options: ["Make food", "Absorb water and minerals", "Produce seeds", "Release oxygen"], gold: 1, lesson: "Local · Plant Structure" },
    { q: "Which force keeps the planets in orbit around the Sun?", options: ["Friction", "Magnetism", "Gravity", "Air resistance"], gold: 2, lesson: "Local · Solar System" },
    { q: "What is the boiling point of pure water at sea level?", options: ["50 °C", "90 °C", "100 °C", "120 °C"], gold: 2, lesson: "Local · Heat" },
    { q: "Which part of the cell contains genetic material?", options: ["Nucleus", "Membrane", "Vacuole", "Ribosome"], gold: 0, lesson: "Local · Cells" },
  ],
};
